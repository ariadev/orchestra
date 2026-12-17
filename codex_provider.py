"""Text-only Codex adapter. The server CLI owns login storage and refresh."""
from contextvars import ContextVar
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from langchain_core.messages import AIMessage, BaseMessage


# Set only inside the discussion runner. Setup and schema requests remain one-shot.
discussion = ContextVar('codex_discussion', default=None)


class CodexError(RuntimeError):
    pass


def codex_env() -> dict[str, str]:
    env = os.environ.copy()
    for name in ('OPENAI_API_KEY', 'CODEX_API_KEY', 'OPENAI_BASE_URL'):
        env.pop(name, None)
    return env


def _run(args: list[str], timeout: int, **kwargs) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(['codex', *args], env=codex_env(), capture_output=True,
                              encoding='utf-8', errors='replace', timeout=timeout, **kwargs)
    except OSError as exc:
        raise CodexError('Install Codex CLI on the server and make it available on PATH.') from exc
    except subprocess.TimeoutExpired as exc:
        raise CodexError('Server Codex CLI timed out.') from exc


class CodexChat:
    def __init__(self, model: str | None = None, effort: str | None = None, scope: str = ""):
        self.scope = scope
        self.model = model
        self.effort = effort
        self.model_name = model or 'Codex default'
        if effort:
            self.model_name += f' · {effort}'

    def invoke(self, messages: list[BaseMessage], schema: dict | None = None) -> AIMessage:
        # Keep discussion content off the command line and out of the server project.
        prompt = 'Answer the following conversation directly. Do not use tools.\n' + json.dumps([
            {'role': 'user' if m.type == 'human' else m.type, 'content': m.content}
            for m in messages
        ], ensure_ascii=False)
        session = discussion.get()
        if session is not None and schema is None:
            return session.invoke(self.model, self.effort, prompt, self.scope)
        args = ['exec', '--ephemeral', '--ignore-user-config', '--skip-git-repo-check',
                '--sandbox', 'read-only', '--json',
                '-c', 'forced_login_method="chatgpt"', '-c', 'web_search="disabled"',
                '-c', 'approval_policy="never"']
        if self.model:
            args.extend(['--model', self.model])
        if self.effort:
            args.extend(['-c', 'model_reasoning_effort=' + json.dumps(self.effort)])
        for feature in ('shell_tool', 'unified_exec', 'view_image', 'apps', 'plugins',
                        'hooks', 'multi_agent', 'image_generation'):
            args.extend(['--disable', feature])
        with TemporaryDirectory() as folder:
            # Replace the coding-agent preamble, not the discussion's role instructions.
            instructions = Path(folder) / 'discussion.md'
            instructions.write_text(
                'You are a text-only discussion assistant. Answer the supplied conversation '
                'directly. Never use tools. Follow the supplied system message and output format.',
                encoding='utf-8',
            )
            args.extend(['-c', 'model_instructions_file=' + json.dumps(str(instructions)),
                         '-c', 'features.skip_host_skill_discovery=true'])
            if schema:
                path = Path(folder) / 'schema.json'
                path.write_text(json.dumps(schema), encoding='utf-8')
                args.extend(['--output-schema', str(path)])
            result = _run([*args, '-'], timeout=180, input=prompt, cwd=folder)
        if result.returncode:
            # CLI diagnostics may include private account information or prompt text.
            raise CodexError('Codex request failed. Check server CLI version, login, model access and usage limits.')
        text = ''
        usage = None
        for line in result.stdout.splitlines():
            if not line.strip():
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError as exc:
                raise CodexError('Unexpected Codex CLI response.') from exc
            if event['type'] == 'turn.failed':
                raise CodexError('Codex turn failed. Check server login and usage limits.')
            if event['type'] == 'item.completed' and event['item']['type'] == 'agent_message':
                text = event['item']['text'].strip()
            if event['type'] == 'turn.completed' and event.get('usage'):
                counts = event['usage']
                inputs, outputs = counts['input_tokens'], counts['output_tokens']
                usage = dict(input_tokens=inputs, output_tokens=outputs, total_tokens=inputs + outputs)
                if counts.get('cached_input_tokens') is not None:
                    usage['input_token_details'] = {'cache_read': counts['cached_input_tokens']}
        if not text:
            raise CodexError('Codex returned no response.')
        return AIMessage(content=text, usage_metadata=usage)
