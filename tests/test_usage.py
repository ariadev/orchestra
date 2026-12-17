import asyncio
import json
import os
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from langchain_core.messages import AIMessage

import events
from api import runner
from codex_provider import discussion
from codex_session import CodexSession
from models import get_llm
from nodes.agents import _history_blocks


class UsageTests(unittest.IsolatedAsyncioTestCase):
    async def test_mixed_models_retain_explicit_transcript(self):
        session = CodexSession()
        self.addAsyncCleanup(session.close)
        session.threads = {('a', ''): 'first', ('b', ''): 'second'}
        state = dict(codex_model='a', agents_config=[{'codex_model': 'a'}, {'codex_model': 'b'}],
                     round_summaries=[], responses=[dict(round=1, agent_name='Sam', role='Planner',
                                                        content='Bring a picnic blanket.')])
        token = discussion.set(session)
        try:
            self.assertNotIn('Bring a picnic blanket.', str(_history_blocks(state, 1, 'Kim')))
            self.assertIn('Bring a picnic blanket.', _history_blocks(state, 2, 'Kim')[2])
        finally:
            discussion.reset(token)

    def test_missing_usage_is_not_a_cache_miss(self):
        usage = {}
        token = events.usage_ctx.set(usage)
        try:
            events.record_usage(AIMessage(content='unknown'))
            events.record_usage(AIMessage(content='no cache detail', usage_metadata={
                'input_tokens': 8, 'output_tokens': 2, 'total_tokens': 10,
            }))
        finally:
            events.usage_ctx.reset(token)
        self.assertEqual(usage['missing_calls'], 1)
        self.assertEqual(usage['missing_cache_calls'], 2)
        self.assertEqual(usage['total_tokens'], 10)

    @patch.dict(os.environ, OPENAI_API_KEY='test')
    def test_agent_cache_routing(self):
        for session in ('one', 'two'):
            for name in ('A', 'B'):
                model = get_llm({'session_id': session}, 'gpt-5.4', 0.8, {'name': name})
                self.assertEqual(model._get_request_payload('test')['prompt_cache_key'], session)

    @patch('api.runner.db.save_session', new_callable=AsyncMock)
    @patch('codex_session.asyncio.create_subprocess_exec')
    async def test_usage_across_clarification_and_replay(self, run, save):
        replies = [
            '{"definition":"Picnic","questions":["Where?"]}',
            '{"needs_clarification":true,"clarification_question":"Which park?"}',
            '{"needs_clarification":false,"response":"Meet by the lake."}', '{"response":"Bring food."}', '{}',
            '{"summary":"Picnic","deliverable":"Lake"}',
        ]
        proc = run.return_value = MagicMock(returncode=None)
        proc.stdin.drain = AsyncMock()
        proc.wait = AsyncMock()
        proc.stdout = asyncio.StreamReader()
        turns = []
        threads = []

        def send(data):
            proc.stdout.feed_data(json.dumps(data).encode() + b'\n')

        def respond(line):
            msg = json.loads(line)
            method, params = msg['method'], msg['params']
            if method == 'initialized':
                return
            result = {}
            if method == 'account/read':
                result = {'account': {'type': 'chatgpt'}}
            elif method == 'thread/start':
                threads.append(params)
                result = {'thread': {'id': f'thread-{len(threads)}'}}
            elif method == 'turn/start':
                i = len(turns)
                turns.append(params)
                result = {'turn': {'id': str(i)}}
            send({'id': msg['id'], 'result': result})
            if method == 'turn/start':
                ids = dict(threadId=params['threadId'], turnId=str(i))
                for chunk in (replies[i][:-3], replies[i][-3:]):
                    send(dict(method='item/agentMessage/delta', params=dict(**ids, delta=chunk)))
                send(dict(method='item/completed', params=dict(
                    **ids, item=dict(type='agentMessage', text=replies[i]))))
                last = dict(inputTokens=1200, outputTokens=50, cachedInputTokens=1024 if i else 0)
                send(dict(method='thread/tokenUsage/updated', params=dict(
                    **ids, tokenUsage=dict(last=last, total={'inputTokens': 99999}))))
                send(dict(method='turn/completed', params=dict(
                    **ids, turn=dict(id=str(i), status='completed'))))

        proc.stdin.write.side_effect = respond
        sid, _ = runner.create_session()
        config = {'topic': 'Picnic', 'provider': 'codex', 'discussion_rounds': 1,
                  'response_style': 'concise', 'agents': [
                      {'name': name, 'role': 'Organizer', 'persona': 'Plan logistics.'}
                      for name in ('Sam', 'Kim')]}
        await runner.start_session(sid, config)
        previews = []
        async with asyncio.timeout(10):
            async for line in runner.stream_session(sid):
                event = json.loads(line.removeprefix('data: '))
                if event['type'] == 'answer_delta':
                    previews.append((event['stage'], event['agent'], event['delta']))
                if event['type'] == 'agent_response':
                    self.assertIn(event['content'], ['Meet by the lake.', 'Bring food.'])
                if event['type'] == 'clarification_request':
                    self.assertEqual(event['usage']['calls'], 2)
                    self.assertTrue(runner.session_is_interrupted(sid))
                    await runner.resume_session(sid, 'Lake Park')
        self.assertEqual(''.join(delta for _, _, delta in previews), 'PicnicMeet by the lake.Bring food.Lake')
        self.assertIn(('agent', 'Sam', 'Meet by the lake'), previews)
        self.assertEqual(previews[-1], ('synthesis', '', 'e'))
        self.assertNotIn('answer_delta', str(save.call_args.args[3]))
        self.assertEqual(event['type'], 'session_end')
        self.assertEqual(event['usage'], dict(calls=6, total_tokens=7500, input_tokens=7200,
                                              output_tokens=300, cached_input_tokens=5120,
                                              missing_calls=0, missing_cache_calls=0))
        self.assertEqual(json.loads(save.call_args.args[3][-1]), event)
        run.assert_awaited_once()
        proc.stdin.close.assert_called_once()
        self.assertFalse(os.path.exists(run.call_args.kwargs['cwd']))
        self.assertEqual(len(threads), 3)
        self.assertTrue(all(t['ephemeral'] and not t['environments'] for t in threads))
        self.assertEqual([turn['threadId'] for turn in turns],
                         ['thread-1', 'thread-2', 'thread-2', 'thread-3', 'thread-1', 'thread-1'])
        prompts = [turn['input'][0]['text'] for turn in turns]
        self.assertNotIn('Meet by the lake.', prompts[3])
        self.assertIn('Lake Park', prompts[3])
        self.assertIn('Meet by the lake.', prompts[4])
        self.assertIn('Bring food.', prompts[4])
        self.assertNotIn('Meet by the lake.', prompts[5])
        for prompt in prompts[1:4]:
            self.assertIn('1–2 short', prompt)
            self.assertNotIn('3–5', prompt)
        self.assertIn('Keep the deliverable brief', prompts[-1])
