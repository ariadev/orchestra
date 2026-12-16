import json
import os
import subprocess
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from api import runner
from api.main import app
from api.schemas import SessionRequest
from codex_provider import CodexChat


SESSION = {
    'topic': 'Community picnic',
    'agents': [{'name': 'Sam', 'role': 'Organizer', 'persona': 'Plan logistics.'}],
    'discussion_rounds': 1,
}


class CodexTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    @patch('codex_provider.subprocess.run')
    def test_status_and_session_reject_api_key_login(self, run):
        run.return_value = subprocess.CompletedProcess([], 0, '', 'Logged in using an API key: secret')
        status = self.client.get('/ai/codex-status')
        self.assertFalse(status.json()['available'])
        self.assertNotIn('secret', status.text)
        response = self.client.post('/sessions', json={**SESSION, 'provider': 'codex'})
        self.assertEqual(response.status_code, 503)
        self.assertNotIn('secret', response.text)

    @patch.dict(os.environ, OPENAI_API_KEY='secret', CODEX_API_KEY='secret')
    @patch('codex_provider.subprocess.run')
    def test_persona_uses_cli_without_api_keys(self, run):
        run.side_effect = [
            subprocess.CompletedProcess([], 0, '', 'Logged in using ChatGPT'),
            subprocess.CompletedProcess([], 0, json.dumps({
                'type': 'item.completed', 'item': {'type': 'agent_message', 'text': 'Plan logistics.'}
            }), ''),
        ]
        response = self.client.post('/ai/generate-persona', json={
            'topic': SESSION['topic'], 'role': 'Organizer', 'provider': 'codex',
        })
        self.assertEqual(response.json(), {'persona': 'Plan logistics.'})
        args, kwargs = run.call_args
        self.assertIn('read-only', args[0])
        self.assertNotIn(SESSION['topic'], str(args))
        self.assertIn(SESSION['topic'], kwargs['input'])
        self.assertNotIn('OPENAI_API_KEY', kwargs['env'])
        self.assertNotIn('CODEX_API_KEY', kwargs['env'])

    def test_default_and_unknown_provider(self):
        self.assertEqual(SessionRequest(**SESSION).provider, 'openai')
        response = self.client.post('/sessions', json={**SESSION, 'provider': 'invalid'})
        self.assertEqual(response.status_code, 422)

    @patch('events._emit')
    @patch('models.ChatOpenAI', side_effect=AssertionError('API fallback'))
    @patch.object(CodexChat, 'invoke')
    def test_provider_survives_clarification(self, invoke, api, emit):
        invoke.side_effect = [AIMessage(content=text) for text in [
            '{"definition":"Picnic","questions":["Where?"]}',
            '{"needs_clarification":true,"clarification_question":"Which park?"}',
            'Meet by the lake.', '{}', '{"summary":"Picnic","deliverable":"Lake"}',
        ]]
        session_id = str(uuid4())
        self.assertFalse(runner._execute_graph({**SESSION, 'provider': 'codex'}, session_id))
        self.assertTrue(runner._resume_graph(session_id, 'Lake Park'))
        self.assertEqual(invoke.call_count, 5)
        api.assert_not_called()
        self.assertEqual(emit.call_args.args[0]['type'], 'session_end')
