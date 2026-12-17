"""
Streaming NDJSON event emitter.
Routes to a per-session asyncio Queue when running inside the FastAPI server —
controlled via the _queue_ctx contextvar, which run_in_executor inherits from
the calling coroutine's context.
"""
import contextvars
import json
from datetime import datetime

# Set to (queue, loop) by api/runner.py before running the graph in a thread.
_queue_ctx: contextvars.ContextVar = contextvars.ContextVar("_queue_ctx", default=None)

# Mutable per-session totals survive graph interrupts, unlike a thread-local counter.
usage_ctx: contextvars.ContextVar[dict | None] = contextvars.ContextVar("usage", default=None)


def record_usage(result) -> int:
    metadata = getattr(result, "usage_metadata", None) or {}
    total = metadata.get("total_tokens", 0)
    usage = usage_ctx.get()
    if usage is not None:
        details = metadata.get("input_token_details") or {}
        cached = details.get("cache_read")
        increments = {
            "calls": 1,
            "missing_calls": int(not metadata),
            "input_tokens": metadata.get("input_tokens", 0),
            "output_tokens": metadata.get("output_tokens", 0),
            "total_tokens": total,
            "cached_input_tokens": cached or 0,
            "missing_cache_calls": int(cached is None),
        }
        for key, value in increments.items():
            usage[key] = usage.get(key, 0) + value
    return total


# UI labels for opentui rendering
_UI = {
    "session_start":           "◆ session init",
    "facilitator_framing":     "⬡ framing",
    "round_start":             "▶ round",
    "agent_thinking":          "⠿ thinking",
    "agent_response":          "  response",
    "round_end":               "■ round complete",
    "round_extraction":        "⊛ extracting",
    "review":                  "⊹ review",
    "clarification_request":   "? clarification",
    "clarification_answer":    "✓ answered",
    "synthesis":               "◈ synthesis",
    "session_end":             "◆ session end",
    "error":                   "✗ error",
}


def _emit(payload: dict) -> None:
    if payload["type"] != "answer_delta" and (usage := usage_ctx.get()):
        payload["usage"] = usage.copy()
    payload["ts"] = datetime.utcnow().isoformat()
    serialized = json.dumps(payload, ensure_ascii=False)
    ctx = _queue_ctx.get()
    if ctx is not None:
        queue, loop = ctx
        loop.call_soon_threadsafe(queue.put_nowait, serialized)
    else:
        print(serialized, flush=True)


def session_start(topic: str, agents: list, discussion_rounds: int) -> None:
    _emit({
        "type": "session_start",
        "topic": topic,
        "agents": [{"name": a["name"], "role": a["role"], "model": a["model"]} for a in agents],
        "discussion_rounds": discussion_rounds,
        "ui": {"label": _UI["session_start"], "topic_label": "Topic", "agents_label": "Members"},
    })


def facilitator_framing(definition: str, questions: list, output_type: str = "general", model: str = "", tokens: int = 0, *, title: str = "") -> None:
    _emit({
        "type": "facilitator_framing",
        "title": title,
        "definition": definition,
        "questions": questions,
        "output_type": output_type,
        "model": model,
        "tokens": tokens,
        "ui": {
            "label": _UI["facilitator_framing"],
            "definition_label": "Definition",
            "questions_label": "Key Questions",
            "output_type_label": "Output Type",
        },
    })


def round_start(round_num: int) -> None:
    _emit({
        "type": "round_start",
        "round": round_num,
        "ui": {"label": f"{_UI['round_start']} {round_num}"},
    })


def agent_thinking(agent_name: str, role: str) -> None:
    _emit({
        "type": "agent_thinking",
        "agent": agent_name,
        "role": role,
        "ui": {"label": f"{agent_name} — {_UI['agent_thinking']}"},
    })


def agent_response(agent_name: str, role: str, content: str, round_num: int, model: str = "", tokens: int = 0, **details: str) -> None:
    _emit({
        "type": "agent_response",
        **details,
        "agent": agent_name,
        "role": role,
        "content": content,
        "round": round_num,
        "model": model,
        "tokens": tokens,
        "ui": {"label": f"{_UI['agent_response']}: {agent_name}", "role_label": role},
    })


def round_end(round_num: int) -> None:
    _emit({
        "type": "round_end",
        "round": round_num,
        "ui": {"label": f"Round {round_num} complete"},
    })


def round_extraction(
    round_num: int,
    summary: str,
    decisions_added: list,
    items_resolved: list,
    items_added: list,
    open_items: list,
    blocker: dict | None = None,
    draft_sections: list[dict[str, str]] | None = None,
) -> None:
    _emit({
        "type": "round_extraction",
        "round": round_num,
        "summary": summary,
        "decisions_added": decisions_added,
        "items_resolved": items_resolved,
        "items_added": items_added,
        "open_items": open_items,
        **({"blocker": blocker} if blocker is not None else {}),
        **({"draft_sections": draft_sections} if draft_sections else {}),
        "ui": {
            "label": f"{_UI['round_extraction']} round {round_num}",
            "summary_label": "Round Summary",
            "decisions_label": "Decisions Reached",
            "open_items_label": "Active Tensions & Questions",
        },
    })


def review(decision: str, reason: str, round_num: int) -> None:
    decision_fa = "Continue" if decision == "continue" else "Synthesis"
    _emit({
        "type": "review",
        "decision": decision,
        "reason": reason,
        "round": round_num,
        "ui": {
            "label": _UI["review"],
            "decision_label": decision_fa,
            "reason_label": "Reason",
        },
    })


def clarification_request(
    agent_name: str,
    agent_role: str,
    question: str,
    why_it_matters: str,
    round_num: int,
) -> None:
    """Emitted when an agent pauses to request user clarification. Graph is now interrupted."""
    _emit({
        "type": "clarification_request",
        "agent": agent_name,
        "role": agent_role,
        "question": question,
        "why_it_matters": why_it_matters,
        "round": round_num,
        "ui": {
            "label": f"{agent_name} — {_UI['clarification_request']}",
            "question_label": "Question",
            "why_label": "Why this matters",
        },
    })


def clarification_answer(
    agent_name: str,
    question: str,
    answer: str,
    round_num: int,
) -> None:
    """Emitted after user submits answer and graph resumes."""
    _emit({
        "type": "clarification_answer",
        "agent": agent_name,
        "question": question,
        "answer": answer,
        "round": round_num,
        "ui": {"label": f"{agent_name} — {_UI['clarification_answer']}"},
    })


def synthesis(output: dict, model: str = "", tokens: int = 0) -> None:
    _emit({
        "type": "synthesis",
        **output,
        "model": model,
        "tokens": tokens,
        "ui": {
            "label": _UI["synthesis"],
            "output_type_label": "output type",
            "deliverable_label": "deliverable",
            "summary_label": "summary",
            "key_decisions_label": "key decisions",
            "open_questions_label": "open questions",
        },
    })


def session_end(total_rounds: int) -> None:
    _emit({
        "type": "session_end",
        "total_rounds": total_rounds,
        "ui": {"label": _UI["session_end"], "rounds_label": f"Rounds: {total_rounds}"},
    })


def error(message: str) -> None:
    _emit({"type": "error", "message": message, "ui": {"label": _UI["error"]}})


def intervention(kind: str, text: str) -> None:
    _emit({'type': 'intervention', 'kind': kind, 'text': text})


def vote_result(round_num: int, ballots: list[dict]) -> None:
    _emit({'type': 'vote_result', 'round': round_num, 'ballots': ballots})
