from __future__ import annotations
from state import Provider
from api.codex import CodexOptions
from typing import Literal
from pydantic import BaseModel, Field, field_validator, model_validator

_VALID_MODELS = {"gpt-5.4", "gpt-5.4-mini", "gpt-5.4-nano"}
_VALID_OUTPUT_TYPES = {
    "content", "technical_report", "product_spec",
    "strategy", "decision_brief", "general",
}
_VALID_STYLES = {"normal", "concise", "detailed"}
_VALID_LANGUAGES = {"english", "persian"}


class AgentConfig(CodexOptions):
    name: str
    role: str
    persona: str
    model: str = "gpt-5.4"

    @field_validator("name", "role", "persona")
    @classmethod
    def non_empty(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("field must be non-empty")
        return v

    @field_validator("model")
    @classmethod
    def valid_model(cls, v: str) -> str:
        if v not in _VALID_MODELS:
            raise ValueError(f"unknown model '{v}'. Choose from: {', '.join(sorted(_VALID_MODELS))}")
        return v


class Upload(BaseModel):
    name: str = Field(min_length=1, max_length=160, pattern=r'^[^/\\\x00-\x1f]+$')
    data: str = Field(min_length=1, max_length=1_398_104)


class ToolSettings(BaseModel):
    documents: list[Upload] = Field(default_factory=list, max_length=3)
    enabled: bool = False
    web: bool = False
    analysis: bool = False
    max_per_turn: int = Field(default=5, ge=1, le=8)
    max_per_session: int = Field(default=20, ge=1, le=50)


class SessionRequest(CodexOptions):
    tools: ToolSettings = Field(default_factory=ToolSettings)
    provider: Provider = "openai"
    topic: str
    agents: list[AgentConfig]
    discussion_rounds: int = 3
    output_type: str = "general"
    response_style: str = "normal"
    language: str = "english"

    @field_validator("topic")
    @classmethod
    def non_empty_topic(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("topic must be non-empty")
        return v

    @field_validator("agents")
    @classmethod
    def validate_agents(cls, v: list[AgentConfig]) -> list[AgentConfig]:
        if not v:
            raise ValueError("at least one agent is required")
        if len({agent.name.casefold() for agent in v}) != len(v):
            raise ValueError("agent names must be unique")
        if len(v) > 10:
            raise ValueError("maximum 10 agents allowed")
        return v

    @field_validator("discussion_rounds")
    @classmethod
    def cap_rounds(cls, v: int) -> int:
        return min(max(1, v), 5)

    @field_validator("output_type")
    @classmethod
    def valid_output_type(cls, v: str) -> str:
        return v if v in _VALID_OUTPUT_TYPES else "general"

    @field_validator("response_style")
    @classmethod
    def valid_style(cls, v: str) -> str:
        return v if v in _VALID_STYLES else "normal"

    @field_validator("language")
    @classmethod
    def valid_language(cls, v: str) -> str:
        return v if v in _VALID_LANGUAGES else "english"


class SessionResponse(BaseModel):
    session_id: str


class ClarifyRequest(BaseModel):
    answer: str

    @field_validator("answer")
    @classmethod
    def non_empty(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("answer must be non-empty")
        return v


class InterventionRequest(BaseModel):
    kind: Literal['constraint', 'challenge', 'reply', 'vote']
    text: str = Field(default='', max_length=1500)

    @model_validator(mode='after')
    def check_text(self):
        self.text = self.text.strip()
        if self.kind != 'vote' and not self.text:
            raise ValueError('Provide a message for this intervention.')
        return self
