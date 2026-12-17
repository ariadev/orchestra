"""Stream only the public text field of a structured model response."""
from contextvars import ContextVar
import json

from langchain_core.callbacks import BaseCallbackHandler
from langchain_openai import ChatOpenAI

import events

live = ContextVar('live_answers', default=False)
current = ContextVar('answer_preview', default=None)
_FIELDS = {'framing': 'definition', 'agent': 'response', 'synthesis': 'deliverable'}


class Preview(BaseCallbackHandler):
    """Single-pass JSON scanner. Skip nested tool arguments and all non-answer fields."""
    def __init__(self, stage, agent=''):
        self.stage, self.agent = stage, agent
        self.depth = 0
        self.mode = 'outside'
        self.key = ''
        self.escape = ''
        self.high = ''

    def on_llm_new_token(self, token, **kwargs):
        if not isinstance(token, str) or self.mode == 'done':
            return
        out = []
        for char in token:
            if self.mode not in ('string', 'answer'):
                if char.isspace():
                    continue
                if char == '"':
                    self.mode = 'answer' if self.mode == 'value' else 'string'
                    self.key = ''
                    continue
                if (char == ':' and self.mode == 'after_string' and self.depth == 1
                        and self.key == _FIELDS[self.stage]):
                    self.mode = 'value'
                    continue
                if char in '{[':
                    self.depth += 1
                elif char in '}]':
                    self.depth -= 1
                self.mode = 'outside'
                continue
            if self.escape:
                self.escape += char
                if self.escape.startswith('\\u') and len(self.escape) < 6:
                    continue
                try:
                    char = json.loads('"' + self.high + self.escape + '"')
                except ValueError:
                    self.mode = 'done'
                    break
                self.high, self.escape = '', ''
                if len(char) == 1 and 0xD800 <= ord(char) <= 0xDBFF:
                    self.high = json.dumps(char)[1:-1]
                    continue
                char = char.encode('utf-8', 'replace').decode()
            elif char == '\\':
                self.escape = char
                continue
            elif char == '"':
                if self.mode == 'answer':
                    self.mode = 'done'
                    break
                self.mode = 'after_string'
                continue
            if self.mode == 'answer':
                out.append(char)
            elif len(self.key) < 32:
                self.key += char
        if out:
            events._emit(dict(type='answer_delta', stage=self.stage, agent=self.agent, delta=''.join(out)))


def invoke(llm, messages, stage, agent=''):
    if not live.get():
        return llm.invoke(messages)
    preview = Preview(stage, agent)
    if isinstance(llm, ChatOpenAI):
        return llm.invoke(messages, config={'callbacks': [preview]}, stream=True, stream_usage=True)
    token = current.set(preview)
    try:
        return llm.invoke(messages)
    finally:
        current.reset(token)
