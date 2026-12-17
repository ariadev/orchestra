"""Opt-in integration benchmark. Uses real Codex credits but does not write session history."""
import asyncio
from contextlib import aclosing
import json
import os
import unittest
from unittest.mock import AsyncMock, patch

from api import runner
from api.codex import read_catalog


@unittest.skipUnless(os.getenv('ORCHESTRA_LIVE_CACHE') == '1', 'requires live Codex credits')
class LiveCacheTests(unittest.IsolatedAsyncioTestCase):
    @patch('api.runner.db.save_session', new_callable=AsyncMock)
    async def test_cold_to_synthesis(self, save):
        models = (await read_catalog()).models
        model = next((m for m in models if m.is_default), models[0])
        profile = dict(codex_model=model.id, codex_effort=model.default_effort)
        roles = [('Sam', 'Organizer', 'Focus on timing.'), ('Kim', 'Treasurer', 'Stay within budget.'),
                 ('Lee', 'Gardener', 'Choose suitable garden tasks.')]
        config = dict(**profile, provider='codex', discussion_rounds=1, response_style='concise',
                      topic='Plan a one-hour community garden volunteer meetup on Saturday, with $40 '
                            'for snacks and ten adults. Give a short practical checklist. Assume dry '
                            'weather and all tools provided.',
                      agents=[dict(**profile, name=n, role=r, persona=p) for n, r, p in roles])
        sid, _ = runner.create_session()
        await runner.start_session(sid, config)
        events = []
        async with asyncio.timeout(300), aclosing(runner.stream_session(sid)) as stream:
            async for line in stream:
                event = json.loads(line.removeprefix('data: '))
                events.append(event['type'])
                if event['type'] == 'error':
                    self.fail(event['message'])
                if event['type'] == 'clarification_request':
                    self.assertTrue(runner.session_is_interrupted(sid))
                    await runner.resume_session(sid, 'Make reasonable assumptions.')
                if event['type'] == 'agent_response':
                    self.assertNotIn('"needs_clarification"', event['content'])
                if event['type'] == 'round_extraction':
                    self.assertNotEqual(event['summary'], '(extraction failed)')
                if event['type'] == 'synthesis':
                    self.assertTrue(event['deliverable'].strip())
                    self.assertFalse(event['deliverable'].lstrip().startswith('{'))
        self.assertEqual(events.count('agent_response'), 3)
        self.assertEqual(events[-2:], ['synthesis', 'session_end'])
        usage = event['usage']
        self.assertEqual(usage['calls'], 6 + events.count('clarification_request'))
        self.assertEqual(usage['missing_cache_calls'], 0)
        cached, inputs = usage['cached_input_tokens'], usage['input_tokens']
        print(f'{model.id}: {cached:,}/{inputs:,} input tokens cached ({cached / inputs:.1%})')
        self.assertGreaterEqual(cached / inputs, 0.70)
