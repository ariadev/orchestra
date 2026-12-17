import json
import os
import subprocess
import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from api import runner
from api.codex import Catalog, _profile
from api.main import app
from api.schemas import SessionRequest
from codex_provider import CodexChat, CodexError


SESSION = {
    'topic': 'Community picnic',
    'agents': [{'name': 'Sam', 'role': 'Organizer', 'persona': 'Plan logistics.'}],
    'discussion_rounds': 1,
}

CATALOG = Catalog(profile={'email': 's***@example.org', 'plan': 'plus'}, models=[
    dict(id='complex', name='Complex', description='Analysis', efforts=['medium', 'high'],
         default_effort='medium', is_default=True),
    dict(id='fast', name='Fast', description='Routine tasks', efforts=['low'],
         default_effort='low', is_default=False),
])


class CodexTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_profile_allowlist(self):
        account = dict(type='chatgpt', email='someone@example.org', planType='plus', userId='private')
        self.assertEqual(_profile(account), CATALOG.profile)
        with self.assertRaises(CodexError):
            _profile({'type': 'apiKey'})

    @patch('api.codex.asyncio.create_subprocess_exec')
    def test_status_and_session_reject_api_key_login(self, spawn):
        def fake_rpc(*args, **kwargs):
            proc = MagicMock()
            proc.stdin.drain = AsyncMock()
            proc.wait = AsyncMock()
            proc.stdout.readline = AsyncMock(side_effect=[
                b'{"id":1,"result":{}}',
                b'{"id":2,"result":{"account":{"type":"apiKey","key":"secret"}}}',
            ])
            return proc
        spawn.side_effect = fake_rpc
        status = self.client.get('/ai/codex-status')
        self.assertFalse(status.json()['available'])
        self.assertNotIn('secret', status.text)
        response = self.client.post('/sessions', json={**SESSION, 'provider': 'codex'})
        self.assertEqual(response.status_code, 503)
        self.assertNotIn('secret', response.text)

    @patch.dict(os.environ, OPENAI_API_KEY='secret', CODEX_API_KEY='secret')
    @patch('api.codex.read_catalog', return_value=CATALOG)
    @patch('codex_provider.subprocess.run')
    def test_persona_uses_cli_without_api_keys(self, run, catalog):
        run.side_effect = [
            subprocess.CompletedProcess([], 0, json.dumps({
                'type': 'item.completed', 'item': {'type': 'agent_message', 'text': 'Plan logistics.'}
            }), ''),
        ]
        response = self.client.post('/ai/generate-persona', json={
            'topic': SESSION['topic'], 'role': 'Organizer', 'provider': 'codex',
            'codex_model': 'fast', 'codex_effort': 'low',
        })
        self.assertEqual(response.json(), {'persona': 'Plan logistics.'})
        args, kwargs = run.call_args
        self.assertIn('read-only', args[0])
        self.assertEqual(args[0][args[0].index('--model') + 1], 'fast')
        self.assertIn('model_reasoning_effort="low"', args[0])
        self.assertNotIn(SESSION['topic'], str(args))
        self.assertIn(SESSION['topic'], kwargs['input'])
        self.assertNotIn('OPENAI_API_KEY', kwargs['env'])
        self.assertNotIn('CODEX_API_KEY', kwargs['env'])

    @patch('api.codex.read_catalog', return_value=CATALOG)
    @patch.object(CodexChat, 'invoke', autospec=True)
    def test_team_profiles_are_constrained_to_catalog(self, invoke, catalog):
        member = SESSION['agents'][0]
        invoke.return_value = AIMessage(content=json.dumps({'agents': [
            {**member, 'profile': 'fast:low'}, {**member, 'profile': 'complex:high'},
        ]}))
        body = {'provider': 'codex', 'topic': 'Test', 'codex_effort': 'high'}
        result = self.client.post('/ai/suggest-agents', json=body)
        self.assertEqual(result.status_code, 200)
        chat, messages, schema = invoke.call_args.args
        self.assertEqual((chat.model, chat.effort), ('complex', 'high'))
        self.assertIn('Routine tasks', messages[0].content)
        profile = schema['properties']['agents']['items']['properties']['profile']
        self.assertEqual(set(profile['enum']), {'complex:medium', 'complex:high', 'fast:low'})
        self.assertEqual([(a['codex_model'], a['codex_effort']) for a in result.json()['agents']],
                         [('fast', 'low'), ('complex', 'high')])
        invoke.return_value = AIMessage(content=json.dumps({'agents': [{**member, 'profile': 'fast:high'}]}))
        self.assertEqual(self.client.post('/ai/suggest-agents', json=body).status_code, 502)

    @patch('api.codex.read_catalog', return_value=CATALOG)
    @patch('api.runner.create_session', return_value=('test', None))
    @patch('api.runner.start_session')
    def test_inheritance_and_pair_validation(self, start, create, catalog):
        member = SESSION['agents'][0]
        body = {**SESSION, 'provider': 'codex', 'codex_effort': 'high', 'agents': [
            member, {**member, 'name': 'Kim', 'codex_model': 'fast'},
            {**member, 'name': 'Lee', 'codex_effort': 'medium'},
        ]}
        result = self.client.post('/sessions', json=body)
        self.assertEqual(result.status_code, 202)
        config = start.call_args.args[1]
        self.assertEqual(config['codex_model'], 'complex')
        self.assertEqual([(a['codex_model'], a['codex_effort']) for a in config['agents']],
                         [('complex', 'high'), ('fast', 'low'), ('complex', 'medium')])
        for invalid in [{'codex_model': 'removed'}, {'codex_model': 'fast', 'codex_effort': 'high'}]:
            body['agents'] = [{**member, **invalid}]
            self.assertEqual(self.client.post('/sessions', json=body).status_code, 422)
        create.assert_called_once()

    def test_default_and_unknown_provider(self):
        self.assertEqual(SessionRequest(**SESSION).provider, 'openai')
        response = self.client.post('/sessions', json={**SESSION, 'provider': 'invalid'})
        self.assertEqual(response.status_code, 422)

    @patch('events._emit')
    @patch('models.ChatOpenAI', side_effect=AssertionError('API fallback'))
    @patch.object(CodexChat, 'invoke', autospec=True)
    def test_provider_survives_clarification(self, invoke, api, emit):
        invoke.side_effect = [AIMessage(content=text) for text in [
            '{"definition":"Picnic","questions":["Where?"]}',
            '{"needs_clarification":true,"clarification_question":"Which park?"}',
            'Meet by the lake.', '{}', '{"summary":"Picnic","deliverable":"Lake"}',
        ]]
        session_id = str(uuid4())
        config = {**SESSION, 'provider': 'codex', 'codex_model': 'complex', 'codex_effort': 'high',
                  'agents': [{**SESSION['agents'][0], 'codex_model': 'fast', 'codex_effort': 'low'}]}
        self.assertEqual(runner._execute_graph(config, session_id)["question"], "Which park?")
        self.assertIsNone(runner._resume_graph(session_id, 'Lake Park'))
        self.assertEqual(invoke.call_count, 5)
        self.assertEqual([call.args[0].model_name for call in invoke.call_args_list],
                         ['complex · high', 'fast · low', 'fast · low', 'complex · high', 'complex · high'])
        api.assert_not_called()
        self.assertEqual(emit.call_args.args[0]['type'], 'session_end')
