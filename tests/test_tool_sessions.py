import base64
import ctypes.util
import sys
import json
import os
import unittest
from unittest.mock import patch

from httpx import ASGITransport, AsyncClient
from langchain_core.messages import AIMessage

from api.main import app


@patch.dict(os.environ, OPENAI_API_KEY='offline', TAVILY_API_KEY='offline')
class ToolSessions(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = AsyncClient(transport=ASGITransport(app=app), base_url='http://test', timeout=10)
        self.addAsyncCleanup(self.client.aclose)
        self.file = dict(name='cost.csv', data=base64.b64encode(b'cost\n217\n118').decode())
        self.config = dict(topic='Compare costs', discussion_rounds=2,
                           tools=dict(enabled=True, documents=[self.file]),
                           agents=[dict(name=n, role='Buyer', persona='Compare') for n in ('A','B')])

    async def session(self, turns):
        outputs = [dict(definition='Prices', questions=['Cost?']), *turns,
                   dict(output_type='general', deliverable='Cost [E1]', summary='Done', key_decisions=[])]
        with patch('models.ChatOpenAI.invoke') as invoke, patch('api.runner.db.save_session') as save:
            invoke.side_effect = [AIMessage(content=json.dumps(r)) for r in outputs]
            response = await self.client.post('/sessions', json=self.config)
            self.assertEqual(response.status_code, 202, response.text)
            stream = await self.client.get('/sessions/' + response.json()['session_id'] + '/events')
            events = [json.loads(line[6:]) for line in stream.text.splitlines() if line.startswith('data: ')]
            self.assertEqual(events[-1]['type'], 'session_end', events[-1])
            self.assertEqual(events[-1]['usage']['calls'], len(outputs))
            self.assertNotIn('documents', str(save.call_args.args[2]))
            self.assertNotIn(self.file['data'], str(save.call_args))
            self.assertEqual(events, [json.loads(line) for line in save.call_args.args[3]])
            self.prompts = [c.args[0][-1].content for c in invoke.call_args_list]
            self.events = events

    async def test_private_opening_then_shared_document(self):
        reply = dict(response='ok')
        await self.session([dict(tool='document', args=dict(name='cost.csv')), reply, reply, {}, reply, reply, {}])
        self.assertIn('217', self.prompts[2])
        self.assertNotIn('217', self.prompts[3])
        self.assertIn('217', self.prompts[5])
        self.assertIn('[E1] cost.csv', self.events[-2]['deliverable'])

    @patch('tools.research._tavily', return_value=[dict(url='https://example.org/study', content='Study')])
    async def test_claim_investigation(self, search):
        self.config['tools']['web'] = True
        reply = dict(response='ok')
        await self.session([dict(tool='fact_check', args=dict(claim='Cost rose')),
                            dict(tool='counter_evidence', args=dict(claim='Cost rose')),
                            reply, reply, {}, reply, reply, {}])
        self.assertIn('fact check', search.call_args_list[0].kwargs['query'])
        self.assertIn('contradictory', search.call_args_list[1].kwargs['query'])
        self.assertIn('https://example.org/study', self.events[-2]['deliverable'])

    async def test_invalid_uploads_and_missing_key(self):
        for files in ([self.file] * 4, [self.file] * 2, [dict(name='x.txt', data='!')]):
            self.config['tools']['documents'] = files
            self.assertEqual((await self.client.post('/sessions', json=self.config)).status_code, 422)
        self.config['tools'] = dict(enabled=True, web=True)
        with patch.dict(os.environ, TAVILY_API_KEY=''):
            self.assertEqual((await self.client.post('/sessions', json=self.config)).status_code, 503)

    @unittest.skipUnless(sys.platform == 'linux' and ctypes.util.find_library('seccomp'), 'Linux seccomp')
    async def test_spreadsheet_analysis_and_chart_replay(self):
        self.config['tools']['analysis'] = True
        reply = dict(response='Computed [E1]')
        code = "print(sum(int(r['cost']) for r in csv.DictReader(io.StringIO(documents['cost.csv']))))"
        await self.session([dict(tool='python', args=dict(code=code)),
                            dict(tool='simulate', args=dict(values=[335], growth=0.2, periods=1)),
                            dict(tool='chart', args=dict(title='Costs', labels=['a','b'], values=[217,118])),
                            reply, reply, {}, reply, reply, {}])
        computation, forecast, chart = [e for e in self.events if e.get('status') == 'success']
        self.assertEqual(computation['content'], '335')
        self.assertEqual(forecast['chart']['values'], [335,402])
        self.assertEqual(chart['chart']['labels'], ['a','b'])
        self.assertIn('335', self.prompts[2])

    @patch('tools.analysis.python')
    async def test_analysis_requires_permission(self, execute):
        reply = dict(response='ok')
        await self.session([dict(tool='python', args=dict(code='print(1)')), reply, reply, {}, reply, reply, {}])
        execute.assert_not_called()
        self.assertTrue(any(e.get('status') == 'error' for e in self.events))
