"""
Model registry and provider factory.
"""
from langchain_openai import ChatOpenAI

from codex_provider import CodexChat, discussion
from state import AgentConfig, DiscussionState

AVAILABLE_MODELS = {
    "gpt-5.4":      "gpt-5.4",
    "gpt-5.4-mini": "gpt-5.4-mini",
    "gpt-5.4-nano": "gpt-5.4-nano",
}

# System role defaults for API-key sessions.
FACILITATOR_MODEL = "gpt-5.4"
REVIEWER_MODEL    = "gpt-5.4"
SYNTHESIS_MODEL   = "gpt-5.4"
EXTRACTOR_MODEL   = "gpt-5.4"


def has_shared_history(state: DiscussionState) -> bool:
    """Only omit transcripts when every role has actually used the same thread."""
    session = discussion.get()
    model = state.get("codex_model")
    return (session is not None and model in session.threads
            and all(agent.get("codex_model") == model for agent in state["agents_config"]))


def get_llm(state: DiscussionState, model_id: str, temperature: float,
            agent: AgentConfig | None = None) -> ChatOpenAI | CodexChat:
    if state.get("provider") == "codex":
        # Per-agent overrides have already been resolved against the session defaults.
        choice = agent if agent is not None else state
        return CodexChat(choice.get("codex_model"), choice.get("codex_effort"))
    resolved = AVAILABLE_MODELS.get(model_id, model_id)
    # Agents share the discussion prefix, even when their assignments differ.
    options = {"prompt_cache_key": state["session_id"]} if agent and state.get("session_id") else {}
    return ChatOpenAI(model=resolved, temperature=temperature, model_kwargs=options)


def get_facilitator_llm(state: DiscussionState) -> ChatOpenAI | CodexChat:
    return get_llm(state, FACILITATOR_MODEL, temperature=0.3)


def get_reviewer_llm(state: DiscussionState) -> ChatOpenAI | CodexChat:
    return get_llm(state, REVIEWER_MODEL, temperature=0.1)


def get_synthesis_llm(state: DiscussionState) -> ChatOpenAI | CodexChat:
    return get_llm(state, SYNTHESIS_MODEL, temperature=0.3)


def get_extractor_llm(state: DiscussionState) -> ChatOpenAI | CodexChat:
    return get_llm(state, EXTRACTOR_MODEL, temperature=0.2)


def discussion_context(state: DiscussionState) -> str:
    """Preserve original constraints and answers across independent model calls."""
    definition = state['framing']['definition']
    if has_shared_history(state):
        return definition
    parts = [definition, 'Original request: ' + state['topic']]
    for record in state.get('clarification_history', []):
        parts.append(f"Question: {record['question']}\nUser answer: {record['answer']}")
    return '\n\n'.join(parts)
