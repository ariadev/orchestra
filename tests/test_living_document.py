import json
import unittest
from unittest.mock import patch

from langchain_core.messages import AIMessage

from nodes.extractor import _draft_sections, round_extractor_node


class LivingDocumentTests(unittest.TestCase):
    def test_partial_validation(self):
        section = dict(id='venue', title='Venue', body='Book Oak Hall.')
        for invalid in [None, 'venue', {}, [None, {}, dict(section, id=[]),
                        dict(section, id='../'), dict(section, title=' '),
                        dict(section, body='a' * 6001)]]:
            self.assertEqual(_draft_sections(invalid), [])
        self.assertEqual(_draft_sections([dict(section, id=' Venue ', extra=True),
                                          dict(section, body='Duplicate')]), [section])

    @patch('events._emit')
    @patch('nodes.extractor.get_extractor_llm')
    def test_round_reuses_draft_and_omits_invalid_updates(self, model, emit):
        state = dict(current_round=1, round_version=0, responses=[], topic='Plan',
                     framing=dict(definition='Plan', questions=[]), open_items=[],
                     round_summaries=[], decision_log=[], log_version=0)
        section = dict(id='venue', title='Venue', body='Book Oak Hall.')
        for draft in [[section], False]:
            result = dict(summary='OK', decisions=[], new_items=[], resolved_ids=[], draft_sections=draft)
            model.return_value.invoke.return_value = AIMessage(content=json.dumps(result))
            update = round_extractor_node(state)
            event = emit.call_args.args[0]
            self.assertEqual(event['summary'], 'OK')
            if draft:
                self.assertEqual(event['draft_sections'], draft)
                state.update(update, current_round=2)
            else:
                self.assertNotIn('draft_sections', event)
                self.assertIn(section['body'], model.return_value.invoke.call_args.args[0][-1].content)
        self.assertEqual(model.return_value.invoke.call_count, 2)
