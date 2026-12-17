import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from codex_provider import CodexError
from codex_session import CodexSession


class TimeoutTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.session = CodexSession()
        self.session.proc = AsyncMock(returncode=0)
        self.session.threads[('test', '')] = 'thread'
        self.session._request = AsyncMock(return_value={'turn': {'id': 'turn'}})
        self.addAsyncCleanup(self.session.close)

    async def run_turn(self):
        return await self.session._turn('test', 'medium', 'prompt', '')

    @patch('codex_session._IDLE_SECONDS', 0.15)
    async def test_active_generation_outlives_idle_window(self):
        queue = asyncio.Queue()
        self.session._read = queue.get
        ids = {'threadId': 'thread', 'turnId': 'turn'}
        task = asyncio.create_task(self.run_turn())
        for _ in range(5):
            await asyncio.sleep(0.045)
            queue.put_nowait(dict(method='item/agentMessage/delta', params=ids))
        queue.put_nowait(dict(method='item/completed', params=dict(**ids, item=dict(type='agentMessage', text='report'))))
        queue.put_nowait(dict(method='turn/completed', params=dict(**ids, turn=dict(id='turn', status='completed'))))
        self.assertEqual((await task).content, 'report')

    @patch('codex_session._IDLE_SECONDS', 0.05)
    async def test_unrelated_activity_cannot_hide_stall(self):
        async def unrelated():
            await asyncio.sleep(0.005)
            return dict(method='item/agentMessage/delta', params=dict(threadId='other'))
        self.session._read = unrelated
        with self.assertRaisesRegex(CodexError, 'idle'):
            await asyncio.wait_for(self.run_turn(), 1)

    @patch('codex_session._MAX_SECONDS', 0.05)
    async def test_total_limit_still_bounds_a_busy_stream(self):
        async def active():
            await asyncio.sleep(0.005)
            return dict(method='item/agentMessage/delta', params=dict(threadId='thread', turnId='turn'))
        self.session._read = active
        with self.assertRaisesRegex(CodexError, 'limit'):
            await asyncio.wait_for(self.run_turn(), 1)
