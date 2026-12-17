import asyncio
import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from langchain_core.messages import AIMessage

from api import runner
from api.routers import director, sessions


class DirectorTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        app = FastAPI()
        app.include_router(director.router)
        app.include_router(sessions.router)
        self.client = AsyncClient(transport=ASGITransport(app=app), base_url='http://test')
        self.addAsyncCleanup(self.client.aclose)
        self.sid, _ = runner.create_session()
        self.path = f'/sessions/{self.sid}'
        self.config = dict(topic='Venue', provider='codex', discussion_rounds=1,
                           agents=[dict(name=n, role='Planner', persona='Check seats.') for n in ('A', 'B')])

    async def send(self, action, status=202, **fields):
        response = await self.client.post(self.path + '/director', json=dict(action=action, **fields))
        self.assertEqual(response.status_code, status, response.text)

    @patch('api.runner.db.save_session')
    @patch('codex_provider.CodexChat.invoke')
    async def test_pause_between_turns_preserves_clarification(self, invoke, save):
        replies = [dict(definition='Venue', questions=['Where?']),
                   dict(needs_clarification=True, clarification_question='When?'),
                   dict(response='Oak', argument='Fits'), dict(response='Pine', argument='Fits'),
                   dict(summary='Done', decisions=['Oak'], consensus=True, new_items=[], resolved_ids=[]),
                   dict(output_type='general', deliverable='Oak', summary='Done', key_decisions=[])]
        invoke.side_effect = [AIMessage(content=json.dumps(r)) for r in replies]
        events = []
        async with asyncio.timeout(8):
            await runner.start_session(self.sid, self.config)
            async for line in runner.stream_session(self.sid):
                event = json.loads(line[6:])
                events.append(event)
                if event['type'] == 'clarification_request':
                    await self.send('pause')
                    await self.send('pause', 409)
                    await self.send('resume', 409)
                    self.assertTrue(runner.session_is_interrupted(self.sid))
                    await runner.resume_session(self.sid, 'Saturday')
                if event.get('action') == 'paused':
                    self.assertEqual(event['name'], 'B')
                    self.assertFalse(runner.session_is_interrupted(self.sid))
                    await self.send('invite', 422, name='C', role=' ')
                    await self.send('invite', 409, name='a', role='Builder')
                    await self.send('invite', name='C', role='Builder')
                    await self.send('invite', 409, name='c', role='Builder')
                    await self.send('skip')
                    await self.send('skip', 409)
                    self.assertTrue(runner.intervene(self.sid, 'challenge', 'Check price'))
                    await self.send('resume')
                if event['type'] == 'review':
                    await self.send('skip', 409)
        await self.send('pause', 404)
        self.assertEqual([e['agent'] for e in events if e['type'] == 'agent_response'], ['A', 'C'])
        # B was skipped. The analyst cannot certify unanimity on B's behalf.
        self.assertEqual(next(e['decisions_added'] for e in events if e['type'] == 'round_extraction'), [])
        self.assertEqual([e['action'] for e in events if e['type'] == 'director'],
                         ['pause_requested', 'paused', 'invite_requested', 'skip_requested',
                          'resumed', 'skipped', 'invited'])
        self.assertEqual(sum(e['type'] == 'clarification_answer' for e in events), 1)
        self.assertIn('Check price', invoke.call_args_list[3].args[0][-1].content)
        self.assertEqual(events[-1]['type'], 'session_end')

    @patch('api.runner.db.save_session')
    @patch('codex_provider.CodexChat.invoke')
    async def test_initial_pause_does_not_answer_later_clarification(self, invoke, save):
        replies = [dict(definition='Venue', questions=['Where?']),
                   dict(needs_clarification=True, clarification_question='Which city?'),
                   dict(response='Oak'), dict(summary='Done', decisions=[], new_items=[], resolved_ids=[]),
                   dict(output_type='general', deliverable='Oak', summary='Done', key_decisions=[])]
        invoke.side_effect = [AIMessage(content=json.dumps(r)) for r in replies]
        events = []
        async with asyncio.timeout(8):
            await runner.start_session(self.sid, self.config)
            await self.send('pause')
            async for line in runner.stream_session(self.sid):
                event = json.loads(line[6:])
                events.append(event)
                if event.get('action') == 'paused':
                    self.assertEqual(event['name'], 'A')
                    await self.send('skip')
                    await self.send('resume')
                if event['type'] == 'clarification_request':
                    await self.send('pause')
                    result = await self.client.post(self.path + '/clarify', json={'answer': 'Paris'})
                    self.assertEqual(result.status_code, 202)
        self.assertEqual([e['answer'] for e in events if e['type'] == 'clarification_answer'], ['Paris'])
        self.assertEqual([e['agent'] for e in events if e['type'] == 'agent_response'], ['B'])
        self.assertEqual(sum(e['type'] == 'round_start' for e in events), 1)
        self.assertEqual([e['action'] for e in events if e['type'] == 'director'][-1], 'expired')
        self.assertEqual(events[-1]['type'], 'session_end')

    @patch('api.runner.db.save_session')
    @patch('codex_provider.CodexChat.invoke')
    async def test_pause_releases_worker_and_disconnect_discards_checkpoint(self, invoke, save):
        invoke.return_value = AIMessage(content='{"definition":"Venue","questions":["Where?"]}')
        with ThreadPoolExecutor(max_workers=1) as pool, patch.object(runner, '_executor', pool):
            async with asyncio.timeout(8):
                await runner.start_session(self.sid, self.config)
                await self.send('pause')
                stream = runner.stream_session(self.sid)
                async for line in stream:
                    if json.loads(line[6:]).get('action') == 'paused':
                        break
                else:
                    self.fail('Graph did not park')
                self.assertEqual(await asyncio.get_running_loop().run_in_executor(pool, int, '42'), 42)
                await stream.aclose()
        self.assertIsNone(runner._checkpointer.get({'configurable': {'thread_id': self.sid}}))
        self.assertEqual(invoke.call_count, 1)
