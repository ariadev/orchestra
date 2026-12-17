# Orchestra

Orchestra is an open-source multi-agent deliberation system. You define a topic and a set of AI agents — each with a distinct role and perspective — and Orchestra runs a structured, multi-round discussion that culminates in a polished, actionable output: an article, a technical report, a product spec, a strategy document, a decision brief, or a general summary.

It is built on [LangGraph](https://github.com/langchain-ai/langgraph) and [FastAPI](https://fastapi.tiangolo.com/), with a React web interface for real-time session management.

---

## Why Orchestra

Most AI writing tools produce a single perspective. Orchestra simulates the kind of structured deliberation that happens in expert panels, design reviews, or strategic planning sessions — where different voices challenge, refine, and build on each other's thinking before arriving at a conclusion.

The result is output that is more nuanced, better-reasoned, and less likely to miss important angles than anything a single prompt-response cycle can produce.

---

## How it works

A session moves through four stages:

**1. Framing** — A facilitator agent reads your topic and produces a precise definition along with the key questions the discussion needs to address. This grounds all subsequent deliberation.

**2. Deliberation**: Set a maximum of one to five rounds. Each member makes a first proposal without seeing peer replies. Later turns test competing arguments and explain why a position changed or held. A review after each round checks for a complete shared decision with no outstanding questions. Strong agreement can finish the discussion early. A single participant runs to the limit.

**3. Clarification** — Any agent can pause the session to ask you a question when it needs information only you can provide. You answer, and the session resumes exactly where it left off.

**4. Synthesis** — After deliberation ends, a synthesis agent reads the full discussion and produces a structured, formatted artifact tailored to the output type you selected.

```mermaid
flowchart TD
    A([You submit a topic\nand configure agents]) --> B

    B[Facilitator\nFrames the topic into a definition\nand key questions]

    B --> C

    subgraph ROUND ["  Round  "]
        C[Agent 1 responds\nor requests clarification]
        C -->|clarification needed| D[Session pauses\nYou answer]
        D --> C
        C --> E[Agent 2 responds\nblind in round 1]
        E --> F[Agent N responds\ndebates after round 1]
        F --> G[Round summary\nSettled decisions and open questions logged]
    end

    G --> R{Optional vote and review}
    R -->|more debate needed| C
    R -->|consensus or round limit| H

    H[Synthesis\nFull discussion →\nstructured artifact]
    H --> I([Report · Spec · Article\nStrategy · Decision brief])
```

---

## Agent tools (optional)

Select **Enable agent tools** during setup. Panel members can request calculations and evidence when needed. Both providers use the same Orchestra executor, not native shell access. Defaults are 5 requests per turn and 20 per session. Every attempt consumes budget and can add a model call, even on a cache hit. Leave tools off for the original call pattern.

- **Web access** requires `TAVILY_API_KEY` in the server environment or `.env` before startup. Search and page extraction can incur Tavily charges. Fact checks and counter-evidence searches retrieve material for the member to assess, not independently certified verdicts. Queries and URLs go to Tavily. Disable web access for sensitive sessions.
- **Documents**: attach up to three uniquely named TXT, Markdown, PDF, DOCX, CSV or XLSX files (1 MiB and 50,000 extracted characters each). Use UTF-8 text and searchable PDFs. Spreadsheet extraction reads cell contents, not a formula engine. Original uploads aren't stored in replay settings, but queries, excerpts and analysis results can reach the model and persist in history.
- **Data analysis** adds compounding simulations, charts and print-based Python on extracted documents. Python requires Linux with `libseccomp.so.2` and fails closed elsewhere. It runs in a separate process with a syscall allowlist, empty environment, 192 MiB address space, 2 CPU seconds, 4 seconds wall time and bounded output. Keep the server private.
- **Evidence & sources** on the decision board shows tool results. Opening agents see only their own evidence. Later turns and synthesis receive shared excerpts. References like `[E1]` link claims to recorded results by ID, not a guarantee of accuracy. Cited charts appear in the report and its PDF export.

Offline verification: `ORCHESTRA_LIVE_CACHE=0 .venv/bin/python -m unittest discover -s tests` and `cd web && node --test tests/*.test.mjs && npm run build` (Node with TypeScript stripping).

## Features

- **Resizable workspace**: Drag the divider between the transcript and board, or focus it and use the arrow keys. Double-click or press Enter to reset. Your browser remembers the split. Use the left sidebar to switch between Transcript, Meeting and Document. On small screens the sidebar also opens the decision board.
- **Decision board**: Overview highlights the main blocker after each round, why it matters and what would resolve it. The consensus map groups stated positions as assessed by the round analyst, not votes. Compare shows each agent’s latest proposal, trade-off, objections and cited evidence. Draft a challenge or evidence request there, or call a round-wide vote. Timeline preserves round summaries, revisions and resolved questions. Replay uses saved events, so older sessions may lack these details.
- **Live input**: Challenge an assumption or add a binding constraint until final review. New constraints reopen earlier choices. Input reaches subsequent model calls, not a response already in progress. If the round limit has been reached, synthesis handles late input directly.
- **Call a vote**: At round end each member independently chooses a proposal by author or abstains. Each vote request costs one extra model call per member. Results and individual reasons are public on the board. Ballots are advisory, not an automatic decision.

- **Configurable agents** — Define any number of agents with custom names, roles, and personas. Agents can use different models, letting you balance quality and cost per role.

- **AI-assisted setup** — Not sure which agents to use? Orchestra can suggest a panel of agents based on your topic, and generate detailed personas for any role you have in mind.

- **Human-in-the-loop clarification** — Sessions are interruptible. When an agent needs your input, the discussion pauses and waits. Your answer is woven into the agent's response before the session continues.

- **Structured memory** — As rounds progress, Orchestra maintains a living record of settled decisions and open questions. Agents consult this instead of re-reading the full transcript, keeping deliberation sharp in long sessions.

- **Multiple output types** — Choose the format that fits your goal: a written piece, a technical report, a product spec, a strategic plan, a decision brief, or a general summary. The synthesis step is tailored to each format.

- **Response style** — Control verbosity across all agents at once. *Normal* produces 3–5 paragraphs per turn, *concise* trims to 1–2, and *detailed* expands to 5–7 for deeper analysis.

- **Language and RTL support** — Select the output language for the session. Agents, round summaries, and the final synthesis all respond in the chosen language. The session interface switches to right-to-left layout automatically when Persian is selected.

- **Real-time streaming** — Framing, agent answers and the final report appear incrementally over SSE. Temporary `answer_delta` previews are replaced by complete messages and excluded from saved history.

- **Session history** — Completed sessions are saved and can be replayed in full at any time. Export the final synthesis as Markdown or PDF.

---

## Working in a session

- **Reply or mention:** Select a passage in a completed agent turn, then choose **Reply** or **Challenge claim**. Edit the quote and use the name buttons to add @mentions. The whole panel sees the message. A mention neither schedules a turn nor guarantees an answer. The 1,500-character limit includes the header and quote.
- **Director:** Pause before the next turn, resume, skip the next speaker once, or invite an expert by unique name and role (10 participants maximum). These controls cannot interrupt a running call and may expire if no turns remain. **Redirect** sends a challenge. Answer clarification questions in **Transcript**, not with Resume.
- **Document:** Review sections as rounds finish. Accept or reject proposed revisions, edit the current copy, or lock a section. These choices stay in this browser for this session, not in the panel’s context or final synthesis. Use **Request improvement** on an unlocked section to send instructions. Check **Include current section text** to share edits, and choose **Constraint** for binding requirements. Save or cancel edits, then **Export Markdown** to keep the current copy without pending proposals. Export before leaving if storage is unavailable.
- **Meeting:** Follow the current speaker and select a participant to filter the history. Select again to show everyone. This is a text view of the same session, not an audio call. Replay shows saved turns, not live typing.
- **Fork discussion:** From the token bar in a live or saved session, choose a completed round, optionally add an alternate direction, then select **Start fork**. The child continues independently with new model calls. Later turns, uploaded documents and local edits do not carry over. The parent stays unchanged.

## Quick start

**Requirements:** Python 3.12+, Node.js, and either an OpenAI API key or a recent Codex CLI.

**Use existing Codex credits:** Run `codex login status` as the user running Orchestra.
If needed, run `codex login` and sign in with ChatGPT. Start Orchestra without an API key,
then choose **Settings → Codex**. This browser remembers the selection for suggestions,
personas and new discussions. The profile shows a masked email and plan. Use **Refresh**
after changing the server login to reload its model list.

Set a default model and reasoning effort in Settings. These apply to the team creator,
facilitator, extractor, synthesis and members without overrides. The team creator suggests
a supported model and effort for each role. Review them before accepting, then **edit** a
member to change either choice or **Use global** to inherit your defaults. Choosing a new
model resets the effort to that model’s default. Running sessions retain their selections
even when paused for clarification. Higher effort may use more time and credits.

Both providers generate session titles in the existing framing call. Codex mode never falls back
to API billing. Credentials stay with the CLI, which must be on the server’s `PATH`.
Keep this unauthenticated service private: anyone with API access can spend the server account’s credits.
For a separate frontend origin, set `ORCHESTRA_WEB_ORIGINS` to a comma-separated list of trusted origins.

**Recovering a report:** Codex discussion turns allow up to 30 minutes, with a five-minute
inactivity timeout. If a Codex error occurs during final synthesis, open the failed session
from history and choose **Retry synthesis only**. This uses one new call with the original
model and saved transcript, not another debate. A failed retry leaves the prior recording intact.

**Session usage:** Live and replay views show cumulative model calls and tokens for framing,
agent turns (including clarifications), round extraction, votes and synthesis. Setup suggestions and
automatic session naming are separate. Cached tokens are part of input, not additional tokens.
The percentage is cached input divided by total input, not the fraction of calls with hits.
Missing provider counts and older recordings are marked unavailable or partial.
Agents share a prompt prefix and API-key sessions send a session-specific cache key.
Codex uses one private app-server per discussion. Opening proposals and ballots each use
isolated ephemeral threads. The facilitator, extraction, later debate and synthesis use
one shared thread per model.
Threads survive clarification pauses but are never shared between discussions. Each new
model starts cold. Single-model discussions refer to earlier turns instead of copying
the transcript back into each request. Mixed-model sessions still send explicit context.
To benchmark with your signed-in Codex account, run
`ORCHESTRA_LIVE_CACHE=1 python -m unittest discover -s tests -p test_live_cache.py`.
This spends account credits on a three-agent discussion. The 70% target includes the cold
start and is a benchmark for this workload, not a minimum for every session.

### macOS / Linux

```bash
# First-time setup
./orchestra --setup

# API key mode only: add your OpenAI API key to .env
$EDITOR .env

# Launch
./orchestra
```

### Windows (PowerShell)

```powershell
# Allow local scripts to run (one-time, if not already set)
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned

# First-time setup
.\orchestra.ps1 -Setup

# API key mode only: add your OpenAI API key to .env
notepad .env

# Launch
.\orchestra.ps1
```

The API runs on `http://localhost:7890` and the web interface opens at `http://localhost:3000`.

---

## License

MIT
