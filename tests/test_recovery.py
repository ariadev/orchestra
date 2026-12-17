import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from httpx import ASGITransport, AsyncClient
from langchain_core.messages import AIMessage

from api import db
from api.main import app
from codex_provider import CodexError


class RecoveryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.enterContext(patch.object(db, 'DB_PATH', Path(directory.name) / 'test.db'))
        await db.init_db()
        self.client = await self.enterAsyncContext(AsyncClient(transport=ASGITransport(app=app), base_url='http://test'))
        self.url = '/sessions/seed/retry-synthesis'
        self.config = dict(provider='codex', codex_model='original', codex_effort='medium',
                           agents=[dict(name='A')], topic='Pick a venue', discussion_rounds=5)
        self.history = [
            dict(type='facilitator_framing', definition='Venue', questions=['Where?']),
            dict(type='tool_activity', id='E1', tool='document', agent_name='A', round=1,
                 status='success', query='seats.txt', content='Oak has 31 seats.', source='seats.txt'),
            dict(type='agent_response', role='Host', agent='A', round=1, content='Pine fits.'),
            dict(type='round_extraction', round=1, decisions_added=['Pine settled'], open_items=[]),
            dict(type='intervention', kind='constraint', text='Minimum 27 seats'),
            dict(type='clarification_answer', question='When?', answer='Saturday'),
            dict(type='vote_result', round=1, ballots=[dict(agent='A', choice=None, reason='Too small')]),
            dict(type='agent_response', role='Host', agent='A', round=2, content='Choose Oak.'),
            dict(type='round_extraction', round=2, decisions_added=['Oak settled'], open_items=[]),
            dict(type='review', round=2, decision='synthesize'),
            dict(type='error', message='Server Codex turn timed out.', usage=dict(calls=7)),
        ]
        await self.save()

    async def save(self):
        await db.save_session('seed', self.config['topic'], self.config, list(map(json.dumps, self.history)),
                              'error', '2026-12-17')

    @patch('codex_provider.CodexChat.invoke', autospec=True)
    async def test_retry_one_call_rebuilds_history_and_preserves_metadata(self, invoke):
        invoke.return_value = AIMessage(content=json.dumps(dict(output_type='general', deliverable='Book Oak [E1]',
                                                               summary='Oak', key_decisions=['Oak'])))
        response = await self.client.post(self.url)
        self.assertEqual(response.status_code, 200)
        model, messages = invoke.call_args.args
        self.assertEqual((model.model, model.effort), ('original', 'medium'))
        prompt = messages[-1].content
        for fragment in ('Pine fits.', 'Choose Oak.', 'Minimum 27 seats', 'Saturday', 'Too small', 'Oak settled'):
            self.assertIn(fragment, prompt)
        self.assertNotIn('Pine settled', prompt)
        self.assertIn('Oak has 31 seats.', prompt)
        self.assertIn('[E1] seats.txt', response.json()[0]['deliverable'])
        saved = await db.get_session('seed')
        self.assertEqual(saved['events'], self.history[:-1] + response.json())
        self.assertEqual(saved['events'][-1]['usage']['calls'], 8)
        self.assertEqual(saved['config']['completed_rounds'], 2)
        self.assertEqual(saved['status'], 'done')
        self.assertEqual((await self.client.post(self.url)).status_code, 409)
        invoke.assert_called_once()

    @patch('codex_provider.CodexChat.invoke', side_effect=CodexError('timeout'))
    async def test_legacy_timeout_retry_failure_preserves_source(self, invoke):
        self.history.pop(-2)
        self.config['discussion_rounds'] = 2
        await self.save()
        self.assertEqual((await self.client.post(self.url)).status_code, 502)
        self.assertEqual((await db.get_session('seed'))['events'], self.history)
        self.config['discussion_rounds'] = 3
        await self.save()
        self.assertEqual((await self.client.post(self.url)).status_code, 409)
        invoke.assert_called_once()
