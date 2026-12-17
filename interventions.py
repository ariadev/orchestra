"""Session-local input shared by the API loop and the graph worker across interrupts."""
from contextvars import ContextVar
from threading import Lock

from langgraph.types import interrupt

import events


class Controls:
    def __init__(self):
        self.lock = Lock()
        self.inputs: list[tuple[str, str]] = []
        self.vote_pending = False
        self.closed = False

        self.parking: dict | None = None
        self.pause = 'running'
        self.skip = False
        self.invites: list[tuple[str, str]] = []
        self.invited: set[str] = set()

    def direct(self, action: str, agents: list[dict], name: str, role: str) -> None:
        with self.lock:
            if self.closed:
                raise ValueError('Discussion closed.')
            if action == 'pause' and self.pause == 'running':
                self.pause = 'requested'
                _feedback('pause_requested')
            elif action == 'resume' and self.pause == 'paused':
                self.pause = 'resuming'
                _feedback('resumed')
            elif action == 'skip' and not self.skip:
                self.skip = True
                _feedback('skip_requested')
            elif action == 'invite':
                names = {a['name'].casefold() for a in agents} | self.invited
                if name.casefold() in names:
                    raise ValueError('Choose a unique expert name.')
                if len(names) >= 10:
                    raise ValueError('Maximum 10 participants.')
                self.invites.append((name, role))
                self.invited.add(name.casefold())
                _feedback('invite_requested', name=name, role=role)
            else:
                raise ValueError('This action is not available right now.')

    def boundary(self, name: str, number: int) -> bool:
        # The node restarts on resume. Consume the interrupt before any side effects.
        with self.lock:
            if self.pause in ('requested', 'resuming'):
                self.parking = {'name': name, 'round': number}
                interrupt(self.parking)
                self.parking = None
                self.pause = 'running'
            if not self.skip:
                return False
            self.skip = False
            _feedback('skipped', name=name, round=number)
            return True

    def parked(self) -> bool:
        # Called by the event loop only once LangGraph has saved the checkpoint.
        with self.lock:
            if not self.parking:
                return False
            self.pause = 'paused'
            _feedback('paused', **self.parking)
            return True

    def join(self, agents: list[dict], number: int) -> list[dict]:
        with self.lock:
            if not self.invites:
                return agents
            roster = agents.copy()
            for name, role in self.invites:
                # Inherit a provider/model selection already validated for this session.
                roster.append(dict(agents[0], name=name, role=role,
                                   persona=f'As a {role}, independently test assumptions and give concrete advice.'))
                _feedback('invited', name=name, role=role, round=number)
            self.invites.clear()
            return roster

    def expire(self) -> None:
        with self.lock:
            self.closed = True
            if self.pause == 'requested' or self.skip or self.invites:
                _feedback('expired')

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


def _feedback(action: str, **fields) -> None:
    events._emit({'type': 'director', 'action': action, **fields})


controls: ContextVar[Controls | None] = ContextVar('controls', default=None)


def inputs() -> list[tuple[str, str]]:
    session = controls.get()
    return session.snapshot() if session else []


def decisions(state: dict) -> list[str]:
    # A new binding constraint reopens the entire log until it is revalidated.
    if any(kind == 'constraint' for kind, _ in inputs()[state.get('log_version', 0):]):
        return []
    return state['decision_log']
