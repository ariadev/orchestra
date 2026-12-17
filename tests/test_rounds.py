import json
import unittest
from unittest.mock import patch
from uuid import uuid4

from langchain_core.messages import AIMessage

from api import runner
from nodes.extractor import _blocker


class RoundTests(unittest.TestCase):
    def test_blocker_filters_unknowns_and_normalizes_labels(self):
        data = dict(question='Where?', impact='Booking', resolution='Vote', positions=[
            dict(agent='Sam', stance='Oak Hall'), dict(agent='Kim', stance=' oak  hall '),
            dict(agent='Sam', stance=None), dict(agent='Guest', stance='Elsewhere'),
            dict(agent='Lee'), dict(agent='Lee', stance=' '), dict(agent='Lee', stance=1),
            dict(agent=[], stance=None), None,
        ])
        agents = {'Sam', 'Kim', 'Lee'}
        self.assertEqual(_blocker(data, ['Where?'], agents)['positions'], [
            dict(agent=name, stance='Oak Hall') for name in ('Sam', 'Kim')])
        for invalid in [None, [], dict(data, positions={}), dict(data, impact=' '),
                        dict(data, resolution=None), dict(data, question='When?')]:
            self.assertIsNone(_blocker(invalid, ['Where?'], agents))

    @patch('events._emit')
    @patch('codex_provider.CodexChat.invoke')
    def test_round_memory_and_clarification_across_models(self, invoke, emit):
        config = dict(provider='codex', topic='Book before Friday.', discussion_rounds=3,
                      agents=[dict(name=name, role='Planner', persona='Check capacity.', codex_model=name)
                              for name in ('Sam', 'Kim')])
        reply = {'needs_clarification': False, 'response': 'Check both venues.', 'tradeoff': 'Extra time.'}
        blocker = dict(question='Seats?', impact='May rule out Oak.', resolution='Check capacity.',
                       positions=[dict(agent='Sam', stance='Oak'), dict(agent='Kim', stance=None)])
        outputs = [
            {'definition': 'Pick a venue.', 'questions': ['Where?']},
            {'needs_clarification': True, 'clarification_question': 'How many?'}, reply, reply,
            dict(summary='Still disputed.', decisions=['Accessible', ' accessible '],
                 resolved_ids=[], new_items=['Cost?', 'Seats?'], blocker=blocker),
            reply, reply,
            dict(summary='Malformed result.', decisions='Oak', resolved_ids=[1], new_items=None),
            reply, reply,
            dict(summary='Seats confirmed.', decisions=['Accessible', 'Oak'],
                 resolved_ids=[2, 99], new_items=['Cost?', 'Timing?'], blocker=blocker),
            dict(output_type='general', deliverable='Oak', summary='Venue', key_decisions=['Oak']),
        ]
        invoke.side_effect = [AIMessage(content=json.dumps(output)) for output in outputs]
        sid = str(uuid4())
        self.assertEqual(runner._execute_graph(config, sid)['question'], 'How many?')
        self.assertIsNone(runner._resume_graph(sid, '27 attendees'))
        prompts = [call.args[0][-1].content for call in invoke.call_args_list]
        for prompt in prompts[3:]:
            self.assertIn('27 attendees', prompt)
            self.assertIn('Book before Friday.', prompt)
        for index, phase in [(1, 'Explore'), (5, 'Deepen'), (8, 'Converge')]:
            self.assertIn(phase, prompts[index])
        self.assertIn('2. Seats?', prompts[9])
        events = [call.args[0] for call in emit.call_args_list]
        self.assertEqual(next(e for e in events if e['type'] == 'agent_response')['tradeoff'], 'Extra time.')
        self.assertEqual([(e['round'], e['agent']) for e in events if e['type'] == 'agent_response'],
                         [(r, name) for r in (1, 2, 3) for name in ('Sam', 'Kim')])
        first, second, third = [e for e in events if e['type'] == 'round_extraction']
        self.assertEqual(first['blocker'], blocker)
        self.assertNotIn('blocker', second)
        self.assertNotIn('blocker', third)  # Seats was resolved this round.
        self.assertEqual(first['decisions_added'], ['Accessible'])
        self.assertEqual(second['items_resolved'], [])
        self.assertEqual(second['open_items'], ['Cost?', 'Seats?'])
        self.assertEqual(third['items_resolved'], ['Seats?'])
        self.assertEqual(third['items_added'], ['Timing?'])
        self.assertEqual(third['open_items'], ['Cost?', 'Timing?'])
        self.assertEqual(third['decisions_added'], ['Oak'])
        self.assertEqual([e['type'] for e in events[-2:]], ['synthesis', 'session_end'])
        self.assertEqual(events[-1]['total_rounds'], 3)
