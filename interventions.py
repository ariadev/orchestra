"""Session-local input shared by the API loop and the graph worker across interrupts."""
from contextvars import ContextVar
from threading import Lock

import events


class Controls:
    def __init__(self):
        self.lock = Lock()
        self.inputs: list[tuple[str, str]] = []
        self.vote_pending = False
        self.closed = False

    def submit(self, kind: str, text: str) -> bool:
        with self.lock:
            if self.closed or (kind == 'vote' and self.vote_pending):
                return False
            if kind == 'vote':
                self.vote_pending = True
            else:
                self.inputs.append((kind, text))
            events.intervention(kind, text)
            return True

    def snapshot(self) -> list[tuple[str, str]]:
        with self.lock:
            return self.inputs.copy()


controls: ContextVar[Controls | None] = ContextVar('controls', default=None)


def inputs() -> list[tuple[str, str]]:
    session = controls.get()
    return session.snapshot() if session else []


def decisions(state: dict) -> list[str]:
    # A new binding constraint reopens the entire log until it is revalidated.
    if any(kind == 'constraint' for kind, _ in inputs()[state.get('log_version', 0):]):
        return []
    return state['decision_log']
