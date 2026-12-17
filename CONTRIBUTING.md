# Contributing to Orchestra

This guide covers the project architecture, development setup, and conventions for contributing code.

---

## Architecture overview

Orchestra is three loosely-coupled layers:

```
web/          React + Vite frontend (port 3000)
api/          FastAPI backend       (port 7890)
*.py (root)   LangGraph deliberation engine
```

The frontend talks exclusively to the FastAPI layer. The FastAPI layer owns the session lifecycle and drives the LangGraph engine. The engine emits structured events that flow back to the frontend via Server-Sent Events (SSE).

---

## Deliberation engine

The core of the project lives in the root Python files and `nodes/`.

### State (`state.py`)

Graph state is held in `DiscussionState`, a `TypedDict`. A session-local `Controls` inbox in `interventions.py` accepts live input across graph interrupts. Its lock serializes vote acceptance and the final review boundary. Key fields:

| Field | Purpose |
|---|---|
| `topic`, `agents_config`, `discussion_rounds`, `output_type` | Session inputs, set once at start |
| `response_style` | Agent verbosity: `normal` (3–5 paragraphs), `concise` (1–2), `detailed` (5–7) |
| `language` | Output language for all non-facilitator nodes: `english` or `persian` |
| `framing` | Facilitator output: definition + key questions |
| `responses` | Append-only list of every agent response across all rounds |
| `current_round` | Which round is active |
| `round_summaries`, `decision_log`, `open_items` | Compact inter-round memory — agents read these instead of raw transcripts |
| `current_agent_index` | Which agent is currently speaking within a round |
| `current_agent_draft`, `current_agent_tokens` | Scratch fields for the agent pipeline (decide → clarify? → commit) |
| `pending_clarification`, `clarification_answer` | Ephemeral clarification state, set and consumed within one agent turn |
| `clarification_history` | Append-only audit trail of all clarification exchanges |

`responses`, `round_summaries`, and `clarification_history` use `Annotated[List, operator.add]` — LangGraph merges them by appending rather than replacing, which is safe for concurrent-style updates.

### Graph (`graph.py`)

The graph is a `StateGraph` compiled with a checkpointer. The checkpointer is mandatory — it is what makes clarification interrupts resumable.

```
START
  │
  ▼
facilitator
  │
  ▼
agent_decide ──(pending_clarification?)──► agent_clarify
  ▲                                              │
  │                                              ▼
  │ (current_agent_index < len(agents))    agent_commit
  │                                              │
  └──────────────────────────────────────────────┤
                                                 │ (all agents done)
                                                 ▼
                                          round_extractor → review
                                                 │
                              ┌──────────────────┤
                        (more rounds)       (done)
                              │                  ▼
                              └──► agent_decide synthesis
                                                 │
                                                END
```

Routing is handled by three private functions in `graph.py`:
- `_route_after_decide` — checks `pending_clarification`
- `_route_after_commit` — advances `current_agent_index` or exits the round
- `_route_after_review` checks `finish`. A complete consensus can end early. Open questions, split votes, abstentions or new input keep the debate running up to the configured maximum.

### Nodes (`nodes/`)

Each file exports a single node function with the signature `(state: DiscussionState) -> dict`.  Nodes return only the fields they modify — LangGraph merges the partial dict into state.

| File | Node | Responsibility |
|---|---|---|
| `facilitator.py` | `facilitator_node` | Parses topic → `framing` (definition + questions + output_type) |
| `agents.py` | `agent_decide_node` | Prompts agent to respond or request clarification |
| `agents.py` | `agent_clarify_node` | Calls `interrupt()`, pauses graph, receives answer |
| `agents.py` | `agent_commit_node` | Finalises response (optionally integrating clarification); increments `current_agent_index` |
| `review.py` | `review_node` | Runs requested private ballots and publishes the routing decision |
| `extractor.py` | `round_extractor_node` | Compacts round transcript → `round_summaries`, `decision_log`, `open_items`; resets the agent index |
| `synthesis.py` | `synthesis_node` | Reads full transcript and produces the final artifact |

### Clarification interrupt

`agent_clarify_node` calls `langgraph.types.interrupt(pending_clarification)`. This suspends graph execution and saves the checkpoint. The API layer detects `"__interrupt__"` in the result and sets `session["interrupted"] = True`. When the user submits an answer via `POST /sessions/:id/clarify`, `runner.py` calls `graph.invoke(Command(resume=answer), config)` against the same `thread_id`, which restores state and continues from the next node (`agent_commit`).

### Events (`events.py`)

Every node communicates progress by calling typed functions in `events.py` (e.g. `ev.agent_response(...)`, `ev.round_extraction(...)`). These serialize to NDJSON and route to the correct destination:

- **Inside FastAPI**: events go into a per-session `asyncio.Queue`, injected via a `contextvars.ContextVar`. The graph runs in a `ThreadPoolExecutor`; the context var is copied into the thread so it resolves to the right queue.
- **CLI / tests**: falls back to `print()`.

When adding a new node, call the appropriate event function (or add one to `events.py` if needed) rather than printing or logging directly.

### Model registry (`models.py`)

Graph calls use `models.py`. API-key sessions use fixed system models and per-agent `model` values. For Codex, `api/codex.py` reads the server CLI catalog and resolves `codex_model` and `codex_effort` on session creation. System roles use the session defaults and agent nodes pass the resolved agent configuration to `get_llm`. Do not hard-code the account’s Codex models or effort levels.

---

## API layer

The FastAPI app lives in `api/`. It is thin — no business logic, only session orchestration and persistence.

```
api/
├── main.py          App setup, CORS, lifespan (DB init), router registration
├── runner.py        Session lifecycle: create → start → stream → finalize
├── schemas.py       Pydantic request/response models
├── db.py            SQLite read/write via aiosqlite
└── routers/
    ├── sessions.py  POST /sessions, GET /sessions/:id/events, POST /sessions/:id/clarify, CRUD
    └── ai.py        POST /ai/suggest-agents, POST /ai/generate-persona
```

### Session lifecycle (`runner.py`)

1. `create_session()` — allocates a UUID and an `asyncio.Queue`.
2. `start_session()` — spawns `_run_session()` as an `asyncio.Task`.
3. `_run_session()` — copies the context var, runs `_execute_graph()` in the thread pool. If `__interrupt__` appears in the result, sets `interrupted = True`, publishes the clarification request and returns (SSE stream stays open).
4. `stream_session()` — async generator that reads from the queue and yields SSE frames. When the queue sentinel (`None`) arrives, it saves the session to DB and cleans up in-memory state.
5. `resume_session()` — called by the clarification endpoint. Clears `interrupted`, spawns `_run_session()`, which runs `_resume_graph()` via the same thread pool.

The singleton `InMemorySaver` checkpointer is shared across all sessions, keyed by `session_id` as `thread_id`. Sessions are ephemeral in memory — a restart loses active sessions.

---

## Frontend

```
web/src/
├── pages/
│   ├── HomePage.tsx     Session history list; replay / delete
│   ├── SetupPage.tsx    Topic + agent configuration; calls /ai/suggest-agents
│   └── SessionPage.tsx  Live stream and replay rendering
├── lib/
│   ├── api.ts           fetch wrappers: createSession, submitClarification, streamSession
│   └── ai.ts            suggestAgents, generatePersona (with AbortController)
├── types.ts             Event type unions, SessionConfig, SavedSession shapes
└── main.tsx / App.tsx   Router setup
```

The frontend uses no state management library — component state and props carry everything. `SessionPage` manages a `useState` array of events and appends to it as SSE frames arrive. Event rendering is a `switch` on `event.type`.

`SessionPage` derives the text direction from `config.language` and sets `dir="rtl"` on the feed container for Persian. All layout classes inside the feed must use CSS logical properties (`border-s`, `ps-*`, `ms-*`) rather than physical ones (`border-l`, `pl-*`, `ml-*`) so they flip correctly.

---

## Development setup

```bash
./orchestra --setup   # creates .venv, installs Python deps, installs web deps, scaffolds .env
```

Edit `.env` and add `OPENAI_API_KEY`.

```bash
./orchestra           # starts API on :7890 and Vite dev server on :3000
```

To run only the API:

```bash
source .venv/bin/activate
uvicorn api.main:app --port 7890 --reload
```

To run only the frontend:

```bash
cd web && npm run dev
```

**Python version:** 3.12+  
**Node version:** 18+

---

## Adding a new node

1. Create `nodes/yournode.py` and export `your_node(state: DiscussionState) -> dict`.
2. Return only the fields the node modifies.
3. Emit progress via `events.py` (add a new typed function there if needed).
4. Register the node in `graph.py`: `g.add_node("your_node", your_node)`.
5. Wire edges or conditional edges to and from it.

## Adding a new output type

1. Add the string to `_VALID_OUTPUT_TYPES` in `runner.py` and to `AVAILABLE_OUTPUT_TYPES` in `api/schemas.py`.
2. Add a system prompt branch in `nodes/synthesis.py`.
3. Expose it in the frontend `SetupPage` select options.

## Adding a new response style

1. Add the key and its length instruction to `_STYLE_INSTRUCTIONS` in `nodes/agents.py`.
2. Add it to `_VALID_STYLES` in `api/schemas.py`.
3. Add it to the `RESPONSE_STYLES` array in `web/src/pages/SetupPage.tsx` and the `ResponseStyle` union in `web/src/types.ts`.

## Adding a new language

1. Add the key and display label to `_LANGUAGE_INSTRUCTIONS` in `nodes/agents.py`, `_LANGUAGE_LABELS` in `nodes/synthesis.py`, and `_LANGUAGE_LABELS` in `nodes/extractor.py`.
2. Add it to `_VALID_LANGUAGES` in `api/schemas.py`.
3. Add it to the `LANGUAGES` array in `web/src/pages/SetupPage.tsx` and the `Language` union in `web/src/types.ts`.
4. If the language is RTL, the session page layout handles it automatically via `dir="rtl"` — no extra frontend work is needed. Use CSS logical properties (`padding-inline-start`, `border-inline-start`, `margin-inline-start`, `text-align: start`) rather than their physical equivalents anywhere in `.prose-session` or `SessionPage` component classes.

## Adding a new event type

1. Add a typed emitter function to `events.py` and a label entry to `_UI`.
2. Call it from the relevant node.
3. Add the type to the event union in `web/src/types.ts`.
4. Handle it in the `SessionPage` event renderer.

---

## Code conventions

- Node functions are pure: they read state and return a partial dict. Side effects (LLM calls, event emission) happen inside the function but do not leak to caller state.
- New LLM calls belong in `nodes/`, not in `api/` or `runner.py`. The API layer does not call LLMs directly — the two exceptions (`/ai/suggest-agents` and `/ai/generate-persona`) are deliberate utility endpoints, not part of the deliberation engine.
- Do not import `api/` from `nodes/` or root-level files. The engine must stay decoupled from the API layer so it can be driven from the CLI or tests without starting FastAPI.
- Keep `state.py` as the single source of truth for the shape of `DiscussionState`. Do not pass ad-hoc dicts between nodes.
- Pydantic models in `api/schemas.py` are for API boundary validation only. Internal graph state uses the `TypedDict` definitions in `state.py`.

---

## Pull requests

- Open an issue before starting large changes.
- Keep PRs focused — one logical change per PR.
- Test the golden path (full session, export) and clarification interrupt flow manually before submitting.
- There is no automated test suite yet; if you add one, place tests in `tests/` and document how to run them here.


### Live decision board

`POST /sessions/{id}/intervene` accepts `{ "kind": "challenge", "text": "..." }`, a `constraint` with text, or `{ "kind": "vote" }`. The endpoint returns 202 when queued, 409 after closing or for a duplicate pending poll, and 404 for an unknown session. Text is limited to 1500 characters. `intervention`, `vote_result` and `review` events are replayed in stream order. `decision_log` is replaced at extraction so constraints can reopen stale conclusions. `discussion_rounds` is the cap in session configuration, while `session_end.total_rounds` is the actual number completed.

### Session workspace contracts

The following POST routes are relative to `/sessions/{id}`. Expect 202 for acceptance, 404 for an unknown session, 409 for conflicting state and 422 for invalid payloads. Drive the UI from streamed events, not optimistic completion.

- **Replies:** `/intervene` also accepts `{"kind":"reply","text":"@Ada · Round 2\n> Claim\n\n@Sam Any evidence?"}`. Both reply and claim challenge use `reply`. The round, quote and mentions are plain text inside the 1,500-character budget, not routing fields. Replay as an `intervention`.
- **Director:** `/director` accepts `action` of `pause`, `resume`, `skip` or `invite`. Invite requires `name` (1–80 characters, case-insensitively unique) and `role` (1–160). Experts inherit the first agent’s model. Track `director.action` transitions `pause_requested` → `paused` → `resumed`, `skip_requested` → `skipped`, and `invite_requested` → `invited`. Pending actions can end with `expired`. Resume requires a director pause, not a clarification interrupt. Redirect uses `/intervene` with `kind: challenge`.
- **Living document:** `round_extraction.draft_sections` is optional, with up to four changes per round. Each has a stable `id` matching `[a-z0-9][a-z0-9_-]{0,63}`, `title` (1–160 characters) and Markdown `body` (1–6,000). Omission is not deletion. Group versions by ID, keeping the first copy until edited or replaced by acceptance. Fall back to `synthesis.deliverable` only if no sections exist. Store edits, locks and review decisions in session-scoped `localStorage`, never mutate events. Improvement requests send the section title and instructions via `/intervene` as a challenge or constraint. Include the edited body only when the user explicitly opts in.
- **Meeting:** `meetingState.ts` derives seats, speaker and reactions from the existing event sequence, including `director` joins, `agent_response`, `vote_result` and `round_extraction`. Keep participant filtering local and `answer_delta` previews transient. No separate meeting stream or model calls.
- **Branch:** `/branch` accepts `{"round":2,"direction":"Explore a smaller launch"}` (positive integer, optional direction up to 1,500 characters). Return `{session_id, config}` for the child. `session_start.branch` records `parent_session_id`, `round` and `direction`. Require framing and copy through the selected `round_extraction` plus an immediately adjacent same-round `vote_result`. Restore joined experts and discussion state without historical usage, pending controls or document uploads. Submit direction as a challenge and allow at least one more round, even at the parent cap.
