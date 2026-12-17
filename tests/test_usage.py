import asyncio
import json
import os
import subprocess
import unittest
from unittest.mock import AsyncMock, patch

from langchain_core.messages import AIMessage

import events
from api import runner
from models import get_llm


class UsageTests(unittest.IsolatedAsyncioTestCase):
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
    @patch('codex_provider._run')
    async def test_usage_across_clarification_and_replay(self, run, save):
        replies = [
            '{"definition":"Picnic","questions":["Where?"]}',
            '{"needs_clarification":true,"clarification_question":"Which park?"}',
            'Meet by the lake.', '{"response":"Bring food."}', '{}',
            '{"summary":"Picnic","deliverable":"Lake"}',
        ]
        run.side_effect = [subprocess.CompletedProcess([], 0, '\n'.join(map(json.dumps, [
            {'type': 'item.completed', 'item': {'type': 'agent_message', 'text': text}},
            {'type': 'turn.completed', 'usage': {'input_tokens': 1200, 'output_tokens': 50,
                                                 'cached_input_tokens': 1024 if i else 0}},
        ]))) for i, text in enumerate(replies)]
        sid, _ = runner.create_session()
        config = {'topic': 'Picnic', 'provider': 'codex', 'discussion_rounds': 1,
                  'response_style': 'concise', 'agents': [
                      {'name': name, 'role': 'Organizer', 'persona': 'Plan logistics.'}
                      for name in ('Sam', 'Kim')]}
        await runner.start_session(sid, config)
        async with asyncio.timeout(10):
            async for line in runner.stream_session(sid):
                event = json.loads(line.removeprefix('data: '))
                if event['type'] == 'clarification_request':
                    self.assertEqual(event['usage']['calls'], 2)
                    while not runner.session_is_interrupted(sid):
                        await asyncio.sleep(0.01)
                    await runner.resume_session(sid, 'Lake Park')
        self.assertEqual(event['type'], 'session_end')
        self.assertEqual(event['usage'], dict(calls=6, total_tokens=7500, input_tokens=7200,
                                              output_tokens=300, cached_input_tokens=5120,
                                              missing_calls=0, missing_cache_calls=0))
        self.assertEqual(json.loads(save.call_args.args[3][-1]), event)
        self.assertEqual(len({c.kwargs['cwd'] for c in run.call_args_list}), 1)
        prompts = [c.kwargs['input'] for c in run.call_args_list]
        self.assertEqual(prompts[1].split('## This round')[0], prompts[3].split('## This round')[0])
        for prompt in prompts[1:4]:
            self.assertIn('1–2 short', prompt)
            self.assertNotIn('3–5', prompt)
        self.assertIn('Keep the deliverable brief', prompts[-1])
