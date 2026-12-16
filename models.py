"""
Model registry and provider factory.
"""
from langchain_openai import ChatOpenAI

from codex_provider import CodexChat
from state import Provider

AVAILABLE_MODELS = {
    "gpt-5.4":      "gpt-5.4",
    "gpt-5.4-mini": "gpt-5.4-mini",
    "gpt-5.4-nano": "gpt-5.4-nano",
}

# System roles always run on the most capable model.
FACILITATOR_MODEL = "gpt-5.4"
REVIEWER_MODEL    = "gpt-5.4"
SYNTHESIS_MODEL   = "gpt-5.4"
EXTRACTOR_MODEL   = "gpt-5.4"


def get_llm(model_id: str, temperature: float = 0.7, *, provider: Provider = "openai") -> ChatOpenAI | CodexChat:
    resolved = AVAILABLE_MODELS.get(model_id, model_id)
    if provider == "codex":
        return CodexChat()
    return ChatOpenAI(model=resolved, temperature=temperature)


def get_facilitator_llm(provider: Provider = "openai") -> ChatOpenAI | CodexChat:
    return get_llm(FACILITATOR_MODEL, provider=provider, temperature=0.3)


def get_reviewer_llm(provider: Provider = "openai") -> ChatOpenAI | CodexChat:
    return get_llm(REVIEWER_MODEL, provider=provider, temperature=0.1)


def get_synthesis_llm(provider: Provider = "openai") -> ChatOpenAI | CodexChat:
    return get_llm(SYNTHESIS_MODEL, provider=provider, temperature=0.3)


def get_extractor_llm(provider: Provider = "openai") -> ChatOpenAI | CodexChat:
    return get_llm(EXTRACTOR_MODEL, provider=provider, temperature=0.2)
