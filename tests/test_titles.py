import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from langchain_core.messages import AIMessage

from api import db
from nodes.facilitator import facilitator_node


class TitleTests(unittest.IsolatedAsyncioTestCase):
    @patch('events._emit')
    @patch('nodes.facilitator.get_facilitator_llm')
    async def test_live_and_saved_name_match(self, factory, emit):
        with TemporaryDirectory() as folder, patch.object(db, 'DB_PATH', Path(folder) / 'sessions.db'):
            await db.init_db()
            llm = factory.return_value
            llm.model_name = 'offline'
            for provider in ('codex', 'openai'):
                state = dict(provider=provider, topic='Please review our updated project roadmap', language='persian')
                llm.invoke.return_value = AIMessage(content='```json\n{"title":"  برنامه  توسعه پروژه  ","definition":"plan","questions":[]}\n```')
                facilitator_node(state)
                self.assertIn('Persian', llm.invoke.call_args.args[0][0].content)
                event = emit.call_args.args[0]
                self.assertEqual(event['title'], 'برنامه توسعه پروژه')
                await db.save_session(provider, state['topic'], state, [json.dumps(event)], 'done', 'now')
                self.assertEqual((await db.get_session(provider))['name'], event['title'])
            self.assertEqual(llm.invoke.call_count, 2)
            self.assertTrue(all(row['name'] == event['title'] for row in await db.list_sessions()))
