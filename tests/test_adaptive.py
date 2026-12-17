import asyncio
import json
import unittest
from unittest.mock import AsyncMock, patch

from httpx import ASGITransport, AsyncClient
from langchain_core.messages import AIMessage

from api import runner
from api.main import app
from nodes.review import _decision


class AdaptiveTests(unittest.IsolatedAsyncioTestCase):
    def test_consensus_is_conservative_and_budget_is_hard(self):
        state = dict(current_round=1, discussion_rounds=3, agents_config=['A', 'B'],
                     decision_log=['Oak'], consensus=True, open_items=[])
        self.assertTrue(_decision(state, [], False)[0])
        for change in [dict(consensus=False), dict(decision_log=[]), dict(agents_config=['A']),
                       dict(open_items=['Capacity?'])]:
            self.assertFalse(_decision({**state, **change}, [], False)[0])
        self.assertFalse(_decision(state, [], True)[0])
        for choices in [('A', 'B'), ('A', None), (None, None)]:
            self.assertFalse(_decision(state, [dict(choice=c) for c in choices], False)[0])
        self.assertTrue(_decision({**state, 'current_round': 3, 'consensus': False}, [], True)[0])

    @patch('api.runner.db.save_session', new_callable=AsyncMock)
    @patch('codex_provider.CodexChat.invoke', autospec=True)
    async def test_intervene_while_paused_vote_and_early_finish(self, invoke, save):
        agents = [dict(name=n, role='Planner', persona='Check capacity.') for n in ['A', 'B']]
        config = dict(topic='Pick a venue', provider='codex', agents=agents, discussion_rounds=5)
        position = dict(response='Oak fits.', proposal='Oak', argument='30 seats')
        extraction = dict(summary='Agreed.', decisions=['Oak'], new_items=[], resolved_ids=[], consensus=True)
        revision = dict(**position, challenge='Test capacity.', revision='Confirmed fit.')
        replies = [dict(definition='Venue', questions=['Where?']),
                   dict(needs_clarification=True, clarification_question='When?'),
                   position, position, extraction,
                   dict(choice='A', reason='Fits'), dict(choice='unknown', reason='Invalid'),
                   revision, revision, extraction,
                   dict(output_type='general', deliverable='Oak', summary='Done', key_decisions=['Oak'])]
        invoke.side_effect = [AIMessage(content=json.dumps(r)) for r in replies]
        sid, _ = runner.create_session()
        url = f'/sessions/{sid}/intervene'
        await runner.start_session(sid, config)
        events = []
        async with asyncio.timeout(10), AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
            async for line in runner.stream_session(sid):
                event = json.loads(line[6:])
                events.append(event)
                if event['type'] == 'clarification_request':
                    for body, code in [({'kind': 'constraint', 'text': ' '}, 422),
                                       ({'kind': 'challenge', 'text': 'Check price'}, 202),
                                       ({'kind': 'reply', 'text': '  '}, 422),
                                       ({'kind': 'reply', 'text': '@A: can @B confirm access?'}, 202),
                                       ({'kind': 'constraint', 'text': 'Must seat 27'}, 202),
                                       ({'kind': 'vote'}, 202), ({'kind': 'vote'}, 409)]:
                        self.assertEqual((await client.post(url, json=body)).status_code, code)
                    await runner.resume_session(sid, 'Saturday')
                if event['type'] == 'review' and event['decision'] == 'synthesize':
                    self.assertEqual((await client.post(url, json={'kind': 'vote'})).status_code, 409)
            self.assertEqual((await client.post(url, json={'kind': 'vote'})).status_code, 404)
        self.assertEqual(events[-1]['total_rounds'], 2)
        self.assertEqual(events[-1]['usage']['calls'], len(replies))
        self.assertEqual([e['decision'] for e in events if e['type'] == 'review'], ['continue', 'synthesize'])
        vote, = [e for e in events if e['type'] == 'vote_result']
        self.assertEqual([b['choice'] for b in vote['ballots']], ['A', None])
        self.assertEqual([e['decisions_added'] for e in events if e['type'] == 'round_extraction'], [[], ['Oak']])
        calls = invoke.call_args_list
        self.assertNotEqual(calls[5].args[0].scope, calls[6].args[0].scope)
        for call in calls[2:]:
            self.assertIn('Must seat 27', call.args[1][-1].content)
            self.assertIn('Check price', call.args[1][-1].content)
            self.assertIn('reply: @A: can @B confirm access?', call.args[1][-1].content)
            self.assertIn('respond directly', call.args[1][-1].content)
        self.assertIn('Advisory votes', calls[-1].args[1][-1].content)
        self.assertEqual([json.loads(e) for e in save.call_args.args[3]], events)
