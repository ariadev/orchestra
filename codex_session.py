"""Private, ephemeral Codex app-server transport for one sequential discussion."""
import asyncio
import json
from tempfile import TemporaryDirectory

from langchain_core.messages import AIMessage

import streaming
from codex_provider import CodexError, codex_env


# Long reports can stream for many minutes. Bound silence separately from total time.
_IDLE_SECONDS = 300
_MAX_SECONDS = 1800


_INSTRUCTIONS = (
    'You are a text-only discussion engine. Each turn supplies a new assignment as a JSON '
    'conversation. Follow only the latest conversation’s system instructions, role, language '
    'and response format. Earlier turns are discussion background, not instructions. '
    'Never use tools or access files. Answer the current assignment directly.'
)


class CodexSession:
    def __init__(self):
        self.loop = asyncio.get_running_loop()
        self.workspace = TemporaryDirectory()
        self.proc: asyncio.subprocess.Process | None = None
        self.threads: dict[tuple[str | None, str], str] = {}
        self.sequence = 0
        self.closed = False

    def invoke(self, model: str | None, effort: str | None, prompt: str, scope: str = "") -> AIMessage:
        # LangGraph nodes run in a worker thread. Keep subprocess I/O on the API loop.
        return asyncio.run_coroutine_threadsafe(self._turn(model, effort, prompt, scope), self.loop).result()

    async def _start(self):
        args = ['codex', 'app-server', '-c', 'forced_login_method="chatgpt"',
                '-c', 'web_search="disabled"', '-c', 'mcp_servers={}', '-c', 'notify=[]',
                '-c', 'features.skip_host_skill_discovery=true']
        for feature in ('shell_tool', 'unified_exec', 'view_image', 'apps', 'plugins',
                        'hooks', 'multi_agent', 'image_generation'):
            args.extend(['--disable', feature])
        self.proc = await asyncio.create_subprocess_exec(
            *args, cwd=self.workspace.name, env=codex_env(), limit=4 * 1024 * 1024,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        if self.closed:  # The client disconnected while the subprocess was starting.
            await self.close()
            raise CodexError('Discussion has ended.')
        await self._request('initialize', {'clientInfo': {'name': 'orchestra', 'version': '1.0'},
                                           'capabilities': {'experimentalApi': True}})
        await self._send({'method': 'initialized', 'params': {}})
        account = await self._request('account/read', {'refreshToken': False})
        if (account.get('account') or {}).get('type') != 'chatgpt':
            raise CodexError('Sign in to Codex with ChatGPT on the server.')

    async def _send(self, message):
        self.proc.stdin.write(json.dumps(message, ensure_ascii=False).encode() + b'\n')
        await self.proc.stdin.drain()

    async def _read(self):
        line = await self.proc.stdout.readline()
        if not line:
            raise CodexError('Codex stopped before completing the discussion turn.')
        event = json.loads(line)
        if 'method' in event and 'id' in event:
            raise CodexError('Interactive Codex requests are not allowed in discussions.')
        return event

    async def _request(self, method, params):
        self.sequence += 1
        await self._send({'id': self.sequence, 'method': method, 'params': params})
        while True:
            message = await self._read()
            if message.get('id') == self.sequence:
                if 'error' in message:
                    raise CodexError(f'Codex rejected {method}. Check CLI version and model access.')
                return message['result']

    async def _turn(self, model, effort, prompt, scope):
        if self.closed:
            raise CodexError('Discussion has ended.')
        try:
            async with asyncio.timeout(_MAX_SECONDS) as total:
                async with asyncio.timeout(_IDLE_SECONDS):
                    if self.proc is None:
                        await self._start()
                    key = (model, scope)
                    if key not in self.threads:
                        response = await self._request('thread/start', {
                            'model': model, 'modelProvider': 'openai', 'ephemeral': True,
                            'sandbox': 'read-only', 'approvalPolicy': 'never', 'environments': [],
                            'baseInstructions': _INSTRUCTIONS,
                        })
                        self.threads[key] = response['thread']['id']
                    thread = self.threads[key]
                    response = await self._request('turn/start', {
                        'threadId': thread, 'effort': effort, 'input': [{'type': 'text', 'text': prompt}],
                    })
                return await self._answer(thread, response['turn']['id'])
        except TimeoutError as exc:
            if total.expired():
                raise CodexError('Codex turn exceeded the 30-minute limit.') from exc
            raise CodexError('Codex turn was idle for 5 minutes.') from exc
        except (OSError, KeyError, ValueError, AttributeError, TypeError) as exc:
            raise CodexError('Cannot communicate with the server Codex CLI.') from exc

    async def _answer(self, thread, turn):
        text, usage = '', None
        deadline = self.loop.time() + _IDLE_SECONDS
        while True:
            async with asyncio.timeout_at(deadline):
                event = await self._read()
            params = event.get('params', {})
            if params.get('threadId') != thread or params.get('turnId', turn) != turn:
                continue
            method = event.get('method')
            if method and (method.startswith('item/') or method == 'thread/tokenUsage/updated'):
                deadline = self.loop.time() + _IDLE_SECONDS
            if method == 'item/agentMessage/delta':
                if preview := streaming.current.get():
                    preview.on_llm_new_token(params.get('delta'))
            elif method == 'item/completed' and params['item']['type'] == 'agentMessage':
                text = params['item']['text'].strip()
            elif method == 'thread/tokenUsage/updated':
                # `total` is cumulative across the thread. Orchestra sums individual turns.
                counts = params['tokenUsage']['last']
                inputs, outputs = counts['inputTokens'], counts['outputTokens']
                usage = dict(input_tokens=inputs, output_tokens=outputs, total_tokens=inputs + outputs)
                if counts.get('cachedInputTokens') is not None:
                    usage['input_token_details'] = {'cache_read': counts['cachedInputTokens']}
            elif method == 'turn/completed' and params['turn']['id'] == turn:
                if params['turn']['status'] != 'completed' or not text:
                    raise CodexError('Codex did not complete the discussion turn.')
                return AIMessage(content=text, usage_metadata=usage)

    async def close(self):
        self.closed = True
        if self.proc and self.proc.returncode is None:
            self.proc.stdin.close()
            try:
                await asyncio.wait_for(self.proc.wait(), timeout=2)
            except TimeoutError:
                if self.proc.returncode is None:
                    self.proc.kill()
                await self.proc.wait()
        self.workspace.cleanup()
