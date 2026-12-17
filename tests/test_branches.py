import asyncio
import json
import unittest
from copy import deepcopy
from unittest.mock import patch

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from langchain_core.messages import AIMessage

from api import runner
from api.routers.branches import router


class BranchTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        app = FastAPI()
        app.include_router(router)
        self.client = AsyncClient(transport=ASGITransport(app=app), base_url='http://test')
        self.addAsyncCleanup(self.client.aclose)
        self.config = dict(topic='Pick a venue', provider='codex', discussion_rounds=1,
                           agents=[dict(name='A', role='Planner', persona='Check price.')])
        self.prefix = [dict(type='session_start'),
                       dict(type='facilitator_framing', definition='Venue', questions=['Where?'], output_type='general'),
                       dict(type='clarification_answer', agent='A', question='When?', answer='Friday', round=1),
                       dict(type='intervention', kind='constraint', text='Under $500'),
                       dict(type='agent_response', agent='A', role='Planner', round=1, content='Oak Hall', tokens=91),
                       dict(type='round_end', round=1),
                       dict(type='round_extraction', round=1, summary='Oak fits.', decisions_added=['Oak'],
                            open_items=['Seats?'], usage={'calls': 4}),
                       dict(type='vote_result', round=1, ballots=[dict(agent='A', choice='A', reason='Affordable')])]

    @patch('api.db.get_session')
    @patch('api.db.save_session')
    @patch('codex_provider.CodexChat.invoke')
    async def test_saved_round_context_and_fresh_usage(self, invoke, save, get):
        parent = dict(config=dict(self.config, completed_rounds=1,
                                  branch=dict(direction='SECRET', round=2)), events=self.prefix + [
            dict(type='intervention', kind='constraint', text='SECRET'),
            dict(type='agent_response', round=2, content='SECRET'),
            dict(type='synthesis', deliverable='SECRET')])
        get.return_value = deepcopy(parent)
        url = '/sessions/parent/branch'
        self.assertEqual((await self.client.post(url, json=dict(round=0))).status_code, 422)
        self.assertEqual((await self.client.post(url, json=dict(round=2))).status_code, 409)
        replies = [dict(response='Test Elm'), dict(summary='Elm', decisions=[], new_items=[], resolved_ids=[]),
                   dict(output_type='general', deliverable='Elm', summary='Done', key_decisions=[])]
        invoke.side_effect = [AIMessage(content=json.dumps(r)) for r in replies]
        response = await self.client.post(url, json=dict(round=1, direction='  Try a park  '))
        self.assertEqual(response.status_code, 202)
        child = response.json()['session_id']
        async with asyncio.timeout(10):
            events = [json.loads(line[6:]) async for line in runner.stream_session(child)]
        self.assertEqual(events[-1]['type'], 'session_end', events[-1])
        self.assertEqual(events[-1]['usage']['calls'], 3)
        self.assertEqual(events[-1]['total_rounds'], 2)
        self.assertEqual(events[0]['branch'], dict(parent_session_id='parent', round=1, direction='Try a park'))
        self.assertEqual(save.call_args.args[2]['branch'], events[0]['branch'])
        self.assertNotIn('SECRET', str(save.call_args) + str(invoke.call_args_list))
        prompt = invoke.call_args_list[0].args[0][-1].content
        for text in ['Oak Hall', 'Friday', 'Under $500', 'Try a park', 'Affordable', 'Oak fits.']:
            self.assertIn(text, prompt)
        self.assertEqual(get.return_value, parent)

    @patch('api.db.get_session')
    @patch('api.db.save_session')
    @patch('codex_provider.CodexChat.invoke')
    async def test_fork_after_maximum_round_keeps_only_admitted_experts(self, invoke, save, get):
        history = self.prefix + [dict(type='director', action='invited', name='B', role='Buyer', round=2)]
        history.extend(dict(self.prefix[-2], round=n) for n in range(2, 6))
        history.append(dict(type='director', action='invited', name='C', role='Later', round=6))
        get.return_value = dict(config=dict(self.config, discussion_rounds=5, documents={'raw': 'secret'}),
                                events=history)
        invoke.side_effect = [AIMessage(content=json.dumps(r)) for r in [
            dict(response='A'), dict(response='B'), {},
            dict(output_type='general', deliverable='Elm', summary='Done', key_decisions=[])]]
        response = await self.client.post('/sessions/parent/branch', json=dict(round=5))
        self.assertNotIn('documents', response.json()['config'])
        child = response.json()['session_id']
        events = [json.loads(line[6:]) async for line in runner.stream_session(child)]
        self.assertEqual(events[-1]['total_rounds'], 6)
        self.assertEqual([e['agent'] for e in events if e['type'] == 'agent_response' and e['round'] == 6],
                         ['A', 'B'])

    @patch('api.db.save_session')
    @patch('codex_provider.CodexChat.invoke')
    async def test_live_snapshot_does_not_consume_or_close_parent(self, invoke, save):
        parent, queue = runner.create_session()
        runner._sessions[parent]['config'] = self.config
        for event in self.prefix + [dict(type='round_start', round=2)]:
            queue.put_nowait(json.dumps(event))
        queue.put_nowait(None)
        stream = runner.stream_session(parent)
        for _ in self.prefix:
            await anext(stream)
        invoke.side_effect = RuntimeError('Child failure')
        response = await self.client.post(f'/sessions/{parent}/branch', json=dict(round=1))
        child = response.json()['session_id']
        self.assertNotEqual(child, parent)
        self.assertIsNot(runner._sessions[parent]['controls'], runner._sessions[child]['controls'])
        events = [json.loads(line[6:]) async for line in runner.stream_session(child)]
        self.assertEqual(events[-1]['message'], 'Child failure')
        self.assertTrue(runner.session_exists(parent))
        self.assertEqual([json.loads(line[6:]) async for line in stream], [dict(type='round_start', round=2)])
