"""Exercise the real graph with scripted model turns and no provider charges."""
import json
import os
import unittest
from unittest.mock import patch
from uuid import uuid4

from langchain_core.messages import AIMessage

from api import runner
from api.schemas import ToolSettings
from tools import runtime


def request(tool, **args):
    return dict(tool=tool, args=args)


class ToolGraph(unittest.TestCase):
    def run_graph(self, turns, *, names=('A',), answer=None, **options):
        config = dict(provider='codex', topic='Compare prices', discussion_rounds=1,
                      agents=[dict(name=n, role='Buyer', persona='Compare') for n in names],
                      tools=ToolSettings(enabled=True, **options).model_dump())
        outputs = [dict(definition='Prices', questions=['Cost?']), *turns, {},
                   dict(output_type='general', deliverable='Cost [E1] [E99]', summary='Done', key_decisions=[])]
        sid = str(uuid4())
        with patch('codex_provider.CodexChat.invoke') as invoke, patch('events._emit') as emit:
            invoke.side_effect = [AIMessage(content=json.dumps(r)) for r in outputs]
            pending = runner._execute_graph(config, sid)
            if answer:
                self.assertIsNotNone(pending)
                pending = runner._resume_graph(sid, answer)
            self.assertIsNone(pending)
            self.assertEqual(len(outputs), invoke.call_count)
        self.prompts = [c.args[0][-1].content for c in invoke.call_args_list]
        self.events = [c.args[0] for c in emit.call_args_list]
        self.activity = [e for e in self.events if e['type'] == 'tool_activity']
        self.assertEqual(self.events[-1]['type'], 'session_end')

    @patch.dict(os.environ, TAVILY_API_KEY='mock')
    @patch('tools.research._tavily', return_value=[{'raw_content':'The price is 42.'}])
    def test_research_cache_and_citations(self, fetch):
        read = request('read', url='https://example.org/price')
        self.run_graph([read, read, dict(response='42 [E1]')], web=True)
        fetch.assert_called_once()
        self.assertEqual([e['status'] for e in self.activity], ['started', 'success'] * 2)
        self.assertTrue(self.activity[-1]['cached'])
        self.assertIn('The price is 42.', self.prompts[2])
        self.assertIn('[E1] https://example.org/price', self.events[-2]['deliverable'])
        self.assertIn('[unverified]', self.events[-2]['deliverable'])

    def test_budget_survives_interrupt(self):
        calc = request('calculate', expression='6*7')
        self.run_graph([calc, dict(needs_clarification=True, clarification_question='Which?'),
                        calc], max_per_turn=1, answer='first')
        self.assertEqual(len(self.activity), 2)
        self.assertEqual(self.activity[-1]['content'], '42')
        self.assertIn('No requests left', self.prompts[3])
        self.assertIn('42', self.prompts[3])

    @patch('tools.research.search')
    def test_disabled_operation_and_session_cap(self, search):
        self.run_graph([request('search', query='test'), dict(response='unknown'),
                        request('calculate', expression='2+2')], names=('A','B'), max_per_session=1)
        search.assert_not_called()
        self.assertEqual([e['status'] for e in self.activity], ['started', 'error'])
        self.assertIn('No requests left', self.prompts[3])
