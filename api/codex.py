"""Read the signed-in CLI's public picker metadata without opening its auth files."""
import asyncio
import json
from tempfile import TemporaryDirectory

from fastapi import HTTPException
from pydantic import BaseModel

from codex_provider import CodexError, codex_env


class CodexOptions(BaseModel):
    codex_model: str | None = None
    codex_effort: str | None = None


class Model(BaseModel):
    id: str
    name: str
    description: str
    efforts: list[str]
    default_effort: str | None
    is_default: bool


class Catalog(BaseModel):
    profile: dict[str, str | None]
    models: list[Model]

    def resolve(self, selection: CodexOptions, parent: CodexOptions | None = None) -> None:
        """Freeze defaults before saving a session, including over clarification pauses."""
        model_id = selection.codex_model
        effort = selection.codex_effort
        if model_id is None and parent is not None:
            model_id = parent.codex_model
            if effort is None:
                effort = parent.codex_effort
        if model_id is None:
            model = next((m for m in self.models if m.is_default), self.models[0])
        else:
            model = next((m for m in self.models if m.id == model_id), None)
            if model is None:
                raise HTTPException(422, 'Codex model unavailable. Refresh Settings and select another model.')
        if effort is not None and effort not in model.efforts:
            raise HTTPException(422, f'Unsupported effort for {model.name}. Choose a listed effort.')
        selection.codex_model = model.id
        selection.codex_effort = effort if effort is not None else model.default_effort


def _profile(account: dict) -> dict:
    if account.get('type') != 'chatgpt':
        raise CodexError('Run codex login with ChatGPT as the Orchestra server user.')
    local, _, domain = (account.get('email') or '').partition('@')
    return {'email': f'{local[:1]}***@{domain}' if domain else None, 'plan': account.get('planType')}


async def _read_catalog(proc: asyncio.subprocess.Process) -> Catalog:
    sequence = 0

    async def request(method: str, params: dict) -> dict:
        nonlocal sequence
        sequence += 1
        message = {'id': sequence, 'method': method, 'params': params}
        proc.stdin.write(json.dumps(message).encode() + b'\n')
        await proc.stdin.drain()
        while line := await proc.stdout.readline():
            response = json.loads(line)
            if response.get('id') == sequence:
                return response['result']
        raise CodexError('Codex CLI stopped before returning its model list.')

    await request('initialize', {'clientInfo': {'name': 'orchestra', 'version': '1.0'}})
    proc.stdin.write(b'{"method":"initialized","params":{}}\n')
    account = await request('account/read', {'refreshToken': False})
    profile = _profile(account.get('account') or {})
    models = []
    params = {'modelProvider': 'openai', 'includeHidden': False, 'limit': 100}
    while True:
        page = await request('model/list', params)
        for entry in page['data']:
            if entry.get('hidden') or 'text' not in entry.get('inputModalities', ['text']):
                continue
            efforts = [item['reasoningEffort'] for item in entry['supportedReasoningEfforts']]
            default = entry.get('defaultReasoningEffort')
            models.append(Model(
                id=entry['model'], name=entry['displayName'], description=entry.get('description') or '',
                efforts=efforts, default_effort=default if default in efforts else None,
                is_default=entry.get('isDefault', False),
            ))
        if not page.get('nextCursor'):
            break
        params['cursor'] = page['nextCursor']
    if not models:
        raise CodexError('No Codex models are available for this account.')
    return Catalog(profile=profile, models=models)


async def read_catalog() -> Catalog:
    # One private stdio connection per lookup. Never forward RPC errors or raw account data.
    try:
        with TemporaryDirectory() as folder:
            proc = await asyncio.create_subprocess_exec(
                'codex', 'app-server', cwd=folder, env=codex_env(), limit=2**20,
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
            try:
                return await asyncio.wait_for(_read_catalog(proc), timeout=15)
            finally:
                proc.stdin.close()
                try:
                    await asyncio.wait_for(proc.wait(), timeout=2)
                except TimeoutError:
                    proc.kill()
                    await proc.wait()
    except FileNotFoundError as exc:
        raise CodexError('Install Codex CLI on the server and make it available on PATH.') from exc
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise CodexError('Cannot read Codex profile or models. Check CLI version and login.') from exc


async def require_codex(selection: CodexOptions) -> Catalog:
    try:
        catalog = await read_catalog()
    except CodexError as exc:
        raise HTTPException(503, str(exc)) from exc
    catalog.resolve(selection)
    return catalog
