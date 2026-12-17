"""
Round extractor node — runs after each deliberation round.

Reads the raw agent responses for the completed round and produces:
  - A compact round summary (replaces raw text in subsequent rounds)
  - New settled decisions to append to the decision log
  - An updated open items list (resolved items drop off, new ones added)

This is the core of the inter-round memory architecture. Subsequent agents
receive summaries + structured artifacts instead of the full raw transcript.
"""
import json
from langchain_core.messages import SystemMessage, HumanMessage

import events
import interventions
from models import discussion_context, has_shared_history, get_extractor_llm
from state import AgentResponse, DiscussionState, RoundSummary

_SYSTEM = """\
You are a deliberation analyst. You have just observed one round of a structured multi-agent \
deliberation session. Your job is to extract a compact structured record of what happened for \
use in subsequent rounds.

Rules:
- summary: 3-4 sentences. Capture what was argued, what shifted, what emerged, what remains \
contested. Write in past tense. Be specific — name the agents and positions. Discard pleasantries.
- decisions: Only conclusions the agents clearly converged on. If something is still contested, \
it is NOT a decision. Do not duplicate items already in the decision log. Return an empty list \
if nothing was settled.
- consensus: true ONLY if every participant independently supports the same actionable answer,
all key questions are covered, and there is no material disagreement, missing information or
unaddressed organizer challenge. Partial agreement, silence or majority support is not consensus.
- resolved_ids: Use only the integer IDs of current open items actually answered or made
irrelevant this round. A restatement, conditional recommendation, or continued disagreement
is NOT a resolution. Return [] if none. Unlisted items carry forward automatically.
- new_items: Turn each material disagreement or unresolved assumption in the summary into
one actionable question unless already tracked by a current open item ID. This includes
implicit tensions and disputed key questions from the original topic. If agents favor
different options and no IDs exist, new_items MUST contain the disputed tradeoff.
Never repeat or rephrase a tracked item. Keep at most six items total including carried items.
- blocker: Pick the single most material question still open after resolutions and additions.
Copy its text exactly from a retained item or new_items. Return null if none remain.
Explain briefly what decision it affects (impact) and what evidence or choice would settle it
(resolution). Include only agents with a stated position on this question, once each, using
exact speaker names. Use identical short option labels for aligned agents, not individual
summaries. Use null stance only for explicitly undecided agents. Omit unknowns and silence.
- Respond ONLY with valid JSON — no markdown fences, no commentary.

Output schema:
{
  "summary": "<3-4 sentence round digest>",
  "decisions": ["<new settled conclusion>", ...],
  "consensus": false,
  "resolved_ids": [],
  "new_items": ["<new unresolved question>", ...],
  "blocker": {
    "question": "<exact open question>", "impact": "<why it matters>",
    "resolution": "<what would settle it>",
    "positions": [{"agent": "<speaker name>", "stance": "<short option label>"}]
  }
}
"""

_LANGUAGE_LABELS: dict[str, str] = {
    "english": "English",
    "persian": "Persian (Farsi)",
}

_HUMAN_TMPL = """\
## Topic
{definition}

## Key questions
{questions}

## Output language
Write the summary, decisions, open items and blocker text in {language_label}.

## Current decision log (do not duplicate these)
{decision_log_block}

## Current open items by ID
{open_items_block}

## Round {round_num} agent responses
{responses_block}

Extract the structured round record now.
"""


def round_extractor_node(state: DiscussionState) -> dict:
    current_round = state["current_round"]
    events.round_end(current_round)
    framing = state["framing"]

    round_responses = [r for r in state["responses"] if r["round"] == current_round]

    version = len(interventions.inputs())
    settled = interventions.decisions(state)
    decision_log_block = (
        "\n".join(f"- {d}" for d in settled)
        if settled
        else "(none yet)"
    )
    open_items_block = (
        "\n".join(f"{i}. {item}" for i, item in enumerate(state["open_items"], 1))
        if state["open_items"]
        else "(none yet)"
    )
    if current_round > 1 and has_shared_history(state):
        speakers = ", ".join(r["agent_name"] for r in round_responses)
        responses_block = f"Use the completed contributions above from: {speakers}."
    else:
        responses_block = _format_responses(round_responses)

    questions_block = "\n".join(
        f"{i+1}. {q}" for i, q in enumerate(framing["questions"])
    )

    language = state.get("language", "english")
    language_label = _LANGUAGE_LABELS.get(language, "English")

    llm = get_extractor_llm(state)
    messages = [
        SystemMessage(content=_SYSTEM),
        HumanMessage(
            content=_HUMAN_TMPL.format(
                definition=discussion_context(state),
                questions=questions_block,
                language_label=language_label,
                decision_log_block=decision_log_block,
                open_items_block=open_items_block,
                round_num=current_round,
                responses_block=responses_block,
            )
        ),
    ]

    result = llm.invoke(messages)
    events.record_usage(result)
    raw = result.content
    extracted = _parse(raw)
    previous = state["open_items"]
    resolved = extracted["resolved_ids"]
    items_resolved = [item for i, item in enumerate(previous, 1) if i in resolved]
    retained = [item for i, item in enumerate(previous, 1) if i not in resolved]
    items_added = _novel(extracted["new_items"], previous)[:max(0, 6 - len(retained))]
    open_items = retained + items_added
    decisions = _novel(extracted["decisions"], settled)
    # Do not certify positions taken before a new binding constraint was supplied.
    updates = interventions.inputs()
    if any(kind == 'constraint' for kind, _ in updates[state["round_version"]:]):
        settled, decisions = [], []

    summary: RoundSummary = {
        "round": current_round,
        "summary": extracted["summary"],
        "decisions_added": decisions,
        "items_resolved": items_resolved,
        "items_added": items_added,
    }

    events.round_extraction(
        round_num=current_round,
        summary=extracted["summary"],
        decisions_added=decisions,
        items_resolved=items_resolved,
        items_added=items_added,
        open_items=open_items,
        blocker=_blocker(extracted.get("blocker"), open_items,
                         {r["agent_name"] for r in round_responses}),
    )

    return {
        "round_summaries": [summary],
        "decision_log": settled + decisions,
        "log_version": version,
        "consensus": (extracted.get("consensus") is True
                      and all(r["argument"] for r in round_responses)),
        "open_items": open_items,
        "current_agent_index": 0,  # reset for next round
    }


def _blocker(value: object, open_items: list[str], agents: set[str]) -> dict | None:
    """Validate optional display data independently of round memory and consensus."""
    if not isinstance(value, dict) or not isinstance(value.get("positions"), list):
        return None
    fields = ("question", "impact", "resolution")
    if not all(isinstance(value.get(k), str) and value[k].strip() for k in fields):
        return None
    text = {k: value[k].strip() for k in fields}
    if text["question"] not in open_items:
        return None

    positions = {}
    labels = {}
    for entry in value["positions"]:
        if not isinstance(entry, dict) or "stance" not in entry:
            continue
        agent, stance = entry.get("agent"), entry["stance"]
        if not isinstance(agent, str) or agent not in agents or agent in positions:
            continue
        if stance is not None:
            if not isinstance(stance, str) or not stance.strip():
                continue
            stance = " ".join(stance.split())
            stance = labels.setdefault(stance.casefold(), stance)
        positions[agent] = {"agent": agent, "stance": stance}
    return {**text, "positions": list(positions.values())}


def _format_responses(responses: list[AgentResponse]) -> str:
    if not responses:
        return "(no responses)"
    lines = []
    for r in responses:
        lines.append(f"[{r['agent_name']} — {r['role']}]\n{r['content']}")
    return "\n\n---\n\n".join(lines)


def _novel(candidates: list[str], existing: list[str]) -> list[str]:
    seen = {text.strip().casefold() for text in existing}
    result = []
    for text in candidates:
        text = text.strip()
        if text and text.casefold() not in seen:
            seen.add(text.casefold())
            result.append(text)
    return result


def _parse(raw: str) -> dict:
    text = raw.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else text[3:]
        text = text.rsplit("```", 1)[0].strip()
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    if (isinstance(data, dict) and isinstance(data.get("summary"), str)
            and data["summary"].strip() and isinstance(data.get("resolved_ids"), list)
            and all(type(i) is int for i in data["resolved_ids"])
            and all(isinstance(data.get(key), list) and all(isinstance(x, str) for x in data[key])
                    for key in ("decisions", "new_items"))):
        return data
    # A malformed extraction must not silently close the previous agenda.
    return {"summary": "(extraction failed)", "decisions": [], "resolved_ids": [], "new_items": []}
