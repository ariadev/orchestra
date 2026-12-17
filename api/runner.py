from __future__ import annotations
import asyncio
import contextvars
import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import AsyncGenerator

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

import events as ev_module
import streaming
from graph import build_graph
from interventions import Controls, controls
from codex_provider import CodexChat, discussion
from codex_session import CodexSession
from state import ClarificationRequest, DiscussionState
from api import db, branching

_executor = ThreadPoolExecutor(max_workers=10)

# Singleton checkpointer — persists graph state across initial run and resumes.
# Sessions are keyed by session_id used as thread_id.
_checkpointer = InMemorySaver()
_graph = None


def _get_graph():
    global _graph
    if _graph is None:
        _graph = build_graph(_checkpointer)
    return _graph


# Each entry: {
#   "queue": Queue,
#   "config": dict | None,
#   "created_at": str,
#   "interrupted": bool,   # True while waiting for a clarification answer
# }
_sessions: dict[str, dict] = {}

_VALID_OUTPUT_TYPES = {
    "content", "technical_report", "product_spec",
    "strategy", "decision_brief", "general",
}


def create_session() -> tuple[str, asyncio.Queue]:
    session_id = str(uuid.uuid4())
    queue: asyncio.Queue = asyncio.Queue()
    _sessions[session_id] = {
        "queue": queue,
        "history": [],
        "controls": Controls(),
        "config": None,
        "created_at": datetime.utcnow().isoformat(),
        "interrupted": False,
    }
    return session_id, queue


def session_exists(session_id: str) -> bool:
    return session_id in _sessions


def session_is_interrupted(session_id: str) -> bool:
    session = _sessions.get(session_id)
    return session is not None and session.get("interrupted", False)


def live_snapshot(session_id: str) -> dict | None:
    # Read the transcript already delivered to SSE, never drain the parent's queue.
    session = _sessions.get(session_id)
    if session is not None:
        return dict(config=session['config'], events=[json.loads(raw) for raw in session['history']])
    return None


async def start_session(session_id: str, config: dict, *, prefix: list[dict] | None = None) -> None:
    session = _sessions.get(session_id)
    if session is None:
        return
    # Never persist raw uploads or the full extracted corpus in replay settings.
    session["config"] = {k: v for k, v in config.items() if k != "documents"}
    if config.get("provider") == "codex":
        session["codex"] = CodexSession()

    loop = asyncio.get_running_loop()
    asyncio.create_task(_run_session(session_id, loop, _execute_graph, config, session_id, prefix))


def _session_context(session: dict, loop: asyncio.AbstractEventLoop) -> contextvars.Context:
    ctx = contextvars.copy_context()
    ctx.run(controls.set, session["controls"])
    ctx.run(ev_module._queue_ctx.set, (session["queue"], loop))
    ctx.run(ev_module.usage_ctx.set, session.setdefault("usage", {}))
    if codex := session.get("codex"):
        ctx.run(discussion.set, codex)
    return ctx


async def _run_session(
    session_id: str,
    loop: asyncio.AbstractEventLoop,
    operation,
    *args,
) -> None:
    """Publish the question only after the graph has saved its interrupt checkpoint."""
    session = _sessions.get(session_id)
    if session is None:
        return
    ctx = _session_context(session, loop)
    ctx.run(streaming.live.set, True)
    try:
        pending = await loop.run_in_executor(_executor, ctx.run, operation, *args)
        if session_id not in _sessions:
            _checkpointer.delete_thread(session_id)
            return
        if ctx.run(session['controls'].parked):
            return
        if pending is not None:
            session["interrupted"] = True
            ctx.run(ev_module.clarification_request, pending["agent_name"], pending["agent_role"],
                    pending["question"], pending["why_it_matters"], pending["round"])
            return
    except Exception as exc:  # noqa: BLE001
        ctx.run(ev_module.error, str(exc))
        # _emit schedules queue delivery even when called on the loop itself.
        await asyncio.sleep(0)
    await _finalize_session(session_id)


def intervene(session_id: str, kind: str, text: str) -> bool:
    session = _sessions[session_id]
    ctx = _session_context(session, asyncio.get_running_loop())
    return ctx.run(session["controls"].submit, kind, text)


async def resume_session(session_id: str, answer: str) -> None:
    """Resume a graph paused at a clarification interrupt with the user's answer."""
    session = _sessions.get(session_id)
    if session is None:
        raise ValueError(f"Session {session_id} not found")

    session["interrupted"] = False
    loop = asyncio.get_running_loop()
    asyncio.create_task(_run_session(session_id, loop, _resume_graph, session_id, answer))


async def _finalize_session(session_id: str) -> None:
    """Signal stream end and persist events to DB."""
    session = _sessions.get(session_id)
    if session is None:
        return
    with session["controls"].lock:
        session["controls"].closed = True
    if codex := session.pop("codex", None):
        await codex.close()
    _checkpointer.delete_thread(session_id)
    await session["queue"].put(None)


def _execute_graph(config: dict, session_id: str, prefix: list[dict] | None = None) -> ClarificationRequest | None:
    topic: str = config["topic"].strip()
    agents_config: list = [dict(a) for a in config["agents"]]
    discussion_rounds: int = min(int(config.get("discussion_rounds", 3)), 5)
    output_type: str = config.get("output_type", "general")
    if output_type not in _VALID_OUTPUT_TYPES:
        output_type = "general"
    response_style: str = config.get("response_style", "normal")
    language: str = config.get("language", "english")

    for a in agents_config:
        if config.get("provider") == "codex":
            a["model"] = CodexChat(a.get("codex_model"), a.get("codex_effort")).model_name
        else:
            a.setdefault("model", "gpt-5.4")

    if prefix:
        discussion_rounds = config['discussion_rounds']
        ev_module._emit(dict(type='session_start', topic=topic, agents=[
            {k: a[k] for k in ('name', 'role', 'model')} for a in agents_config
        ], discussion_rounds=discussion_rounds, branch=config['branch']))
    else:
        ev_module.session_start(topic, agents_config, discussion_rounds)

    initial_state: DiscussionState = {
        "session_id": session_id,
        "tools": config.get("tools", {}),
        "tool_log": [],
        "documents": config.get("documents", {}),
        "provider": config.get("provider", "openai"),
        "codex_model": config.get("codex_model"),
        "codex_effort": config.get("codex_effort"),
        "topic": topic,
        "agents_config": agents_config,
        "output_type": output_type,
        "response_style": response_style,
        "language": language,
        "framing": None,
        "responses": [],
        "current_round": 0,
        "discussion_rounds": discussion_rounds,
        "synthesis": None,
        "round_summaries": [],
        "decision_log": [],
        "log_version": 0,
        "round_version": 0,
        "votes": [],
        "open_items": [],
        # Per-agent turn orchestration
        "current_agent_index": 0,
        "current_agent_draft": None,
        "current_agent_tokens": 0,
        "pending_clarification": None,
        "clarification_answer": None,
        "clarification_history": [],
    }

    graph = _get_graph()
    graph_config = _graph_config(session_id)
    if prefix:
        inbox = controls.get()
        branching.restore(prefix, initial_state, inbox)
        if direction := config['branch']['direction']:
            inbox.submit('challenge', direction)
        # Seed the child thread at the same edge as a freshly framed discussion.
        graph.update_state(graph_config, initial_state, as_node='facilitator')
        result = graph.invoke(None, graph_config)
    else:
        result = graph.invoke(initial_state, graph_config)
    return result["pending_clarification"] if result.get("__interrupt__") else None


def _graph_config(session_id: str) -> dict:
    # Allow five full rounds of ten participants, including late invitations.
    return {"configurable": {"thread_id": session_id}, "recursion_limit": 200}


def _resume_graph(session_id: str, answer: str) -> ClarificationRequest | None:
    graph = _get_graph()
    graph_config = _graph_config(session_id)
    result = graph.invoke(Command(resume=answer), graph_config)
    return result["pending_clarification"] if result.get("__interrupt__") else None


async def stream_session(session_id: str) -> AsyncGenerator[str, None]:
    session = _sessions.get(session_id)
    if session is None:
        return

    queue = session["queue"]
    collected: list[str] = session["history"]
    final_status = "done"

    try:
        while True:
            item = await queue.get()
            if item is None:
                break
            try:
                kind = json.loads(item).get("type")
                if kind != "answer_delta":
                    collected.append(item)
                if kind == "error":
                    final_status = "error"
            except Exception:
                pass
            yield f"data: {item}\n\n"
    finally:
        config = session.get("config") or {}
        created_at = session.get("created_at", datetime.utcnow().isoformat())
        _sessions.pop(session_id, None)
        if session['controls'].pause == 'paused' or session['interrupted']:
            _checkpointer.delete_thread(session_id)
        if codex := session.pop("codex", None):
            await codex.close()

        if collected and config:
            asyncio.create_task(
                db.save_session(
                    session_id,
                    config.get("topic", ""),
                    config,
                    collected,
                    final_status,
                    created_at,
                )
            )
