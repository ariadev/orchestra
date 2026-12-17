import asyncio
import json
import os
import threading
import unittest
from unittest.mock import patch

from langchain_core.messages import AIMessageChunk
from langchain_core.outputs import ChatGenerationChunk
from langchain_openai import ChatOpenAI

import events
import streaming
from api import runner
from api.routers.sessions import get_session_events


class StreamingTests(unittest.IsolatedAsyncioTestCase):
    @patch('events._emit')
    def test_only_top_level_answer_with_split_escapes(self, emit):
        answer = 'سلام 🌍\n"quoted" \\ test'
        raw = json.dumps(dict(args={'response':'hidden'}, proposal='hidden', response=answer, revision='hidden'))
        for width in (1, 2, 5, 23, len(raw)):
            emit.reset_mock()
            preview = streaming.Preview('agent', 'A')
            for i in range(0, len(raw), width):
                preview.on_llm_new_token(raw[i:i+width])
            self.assertEqual(''.join(c.args[0]['delta'] for c in emit.call_args_list), answer)
        emit.reset_mock()
        for private in [dict(tool='search', args=dict(response='private')), dict(clarification_question='private')]:
            streaming.Preview('agent').on_llm_new_token(json.dumps(private))
        emit.assert_not_called()

    @patch.dict(os.environ, OPENAI_API_KEY='offline')
    @patch('api.runner.db.save_session')
    async def test_openai_sse_precedes_completion(self, save):
        # The provider cannot finish until the SSE consumer receives the first fragment.
        gate = threading.Event()
        def chunks(self, messages, **kwargs):
            yield ChatGenerationChunk(message=AIMessageChunk(content='{"response":"First'))
            if not gate.wait(4):
                raise AssertionError('No live SSE preview')
            yield ChatGenerationChunk(message=AIMessageChunk(content=' second"}', usage_metadata={
                'input_tokens': 2, 'output_tokens': 3, 'total_tokens': 5}), generation_info={'finish_reason':'stop'})

        def turn():
            result = streaming.invoke(ChatOpenAI(model='gpt-5.4'), [('user','topic')], 'agent', 'Alice')
            events.record_usage(result)
            events.agent_response('Alice', 'Planner', json.loads(result.content)['response'], 1, 'test', 5)
            events.session_end(1)

        sid, _ = runner.create_session()
        runner._sessions[sid]['config'] = {'topic':'Test'}
        with patch.object(ChatOpenAI, '_stream', chunks), patch.object(ChatOpenAI, '_generate', side_effect=AssertionError('not streamed')):
            task = asyncio.create_task(runner._run_session(sid, asyncio.get_running_loop(), turn))
            response = await get_session_events(sid)
            received = []
            async with asyncio.timeout(8):
                async for line in response.body_iterator:
                    event = json.loads(line.removeprefix('data: '))
                    received.append(event)
                    if len(received) == 1:
                        self.assertEqual(event.get('delta'), 'First', event)
                        self.assertFalse(task.done())
                        gate.set()
                await task
        self.assertEqual([e['type'] for e in received], ['answer_delta']*2 + ['agent_response','session_end'])
        self.assertEqual(received[1]['delta'], ' second')
        self.assertEqual(received[2]['content'], 'First second')
        self.assertEqual(received[-1]['usage']['total_tokens'], 5)
        self.assertEqual(len(save.call_args.args[3]), 2)
