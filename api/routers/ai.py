from __future__ import annotations
import asyncio
import json
import os

import httpx
from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel
from langchain_core.messages import convert_to_messages

from api.codex import CodexOptions, read_catalog, require_codex
from codex_provider import CodexChat, CodexError
from state import Provider

router = APIRouter(prefix="/ai", tags=["ai"])


@router.get("/codex-status")
async def codex_status(response: Response) -> dict:
    response.headers['Cache-Control'] = 'no-store'
    try:
        catalog = await read_catalog()
    except CodexError as exc:
        return {"available": False, "detail": str(exc)}
    return {"available": True, "detail": "Uses the server’s ChatGPT login and Codex credits.",
            **catalog.model_dump()}


class SuggestRequest(CodexOptions):
    provider: Provider = "openai"
    topic: str


class PersonaRequest(SuggestRequest):
    role: str


class SuggestedAgent(CodexOptions):
    name: str
    role: str
    persona: str


class SuggestResponse(BaseModel):
    agents: list[SuggestedAgent]


class PersonaResponse(BaseModel):
    persona: str


async def _chat(
    messages: list[dict],
    *,
    req: SuggestRequest,
    model: str = "gpt-5.4-nano",
    response_format: dict | None = None,
) -> str:
    if req.provider == "codex":
        schema = response_format["json_schema"]["schema"] if response_format else None
        chat = CodexChat(req.codex_model, req.codex_effort)
        try:
            reply = await asyncio.to_thread(chat.invoke, convert_to_messages(messages), schema)
        except CodexError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return reply.content

    api_key = os.environ.get("OPENAI_API_KEY", "")
    if not api_key:
        raise HTTPException(status_code=503, detail="Choose Codex in Settings or configure OPENAI_API_KEY.")

    payload: dict = {"model": model, "messages": messages, "temperature": 0.7}
    if response_format:
        payload["response_format"] = response_format

    async with httpx.AsyncClient(timeout=30.0) as client:
        res = await client.post(
            "https://api.openai.com/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json=payload,
        )

    if not res.is_success:
        raise HTTPException(status_code=502, detail=f"OpenAI error {res.status_code}")

    content = (
        res.json().get("choices", [{}])[0].get("message", {}).get("content", "").strip()
    )
    if not content:
        raise HTTPException(status_code=502, detail="Empty response from model")
    return content


@router.post("/suggest-agents", response_model=SuggestResponse, response_model_exclude_none=True)
async def suggest_agents(req: SuggestRequest) -> SuggestResponse:
    properties = {key: {"type": "string"} for key in ("name", "role", "persona")}
    profiles = {}
    guidance = ""
    if req.provider == "codex":
        catalog = await require_codex(req)
        # One enum rather than independent model/effort enums rules out invalid combinations.
        profiles = {
            f"{m.id}:{effort or 'default'}": (m.id, effort)
            for m in catalog.models for effort in (m.efforts or [None])
        }
        properties["profile"] = {"type": "string", "enum": list(profiles)}
        guidance = (
            "\nAssign a profile (model:effort) to each agent based on their actual tasks. "
            f"The user's baseline is {req.codex_model}:{req.codex_effort or 'default'}. "
            "Prefer current models. Use fast economical models and low effort for routine tasks, "
            "balanced models and medium effort for drafting and general analysis, and stronger "
            "models with high effort for complex reasoning, technical design or critical review. "
            "Reserve higher efforts for exceptional complexity. Avoid unnecessary cost and do not "
            "force variety when roles have similar needs. Choose only listed profiles.\n"
            + "\n".join(f"{m.id}: {m.description} Efforts: {', '.join(m.efforts) or 'default'}"
                        for m in catalog.models)
        )
    content = await _chat(
        req=req,
        messages=[
            {
                "role": "system",
                "content": (
                    "You design focused AI agent teams for structured discussions. Given a topic, suggest 3–5 agents "
                    "whose perspectives create productive tension and cover the most important angles. "
                    "For each agent: choose a realistic first name, a concise job title, and write a 2–4 sentence persona "
                    "in second person as behavioral instructions covering domain lens, tradeoffs to emphasize, and how to "
                    "engage with other agents when agreeing or pushing back." + guidance
                ),
            },
            {"role": "user", "content": f"Discussion topic: {req.topic[:400]}"},
        ],
        response_format={
            "type": "json_schema",
            "json_schema": {
                "name": "agent_suggestions",
                "strict": True,
                "schema": {
                    "type": "object",
                    "properties": {
                        "agents": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": properties,
                                "required": list(properties),
                                "additionalProperties": False,
                            },
                        },
                    },
                    "required": ["agents"],
                    "additionalProperties": False,
                },
            },
        },
    )

    try:
        agents = []
        for item in json.loads(content)["agents"][:5]:
            if not all(item[key] for key in ("name", "role", "persona")):
                continue
            model, effort = profiles[item["profile"]] if profiles else (None, None)
            agents.append(SuggestedAgent(name=item["name"], role=item["role"], persona=item["persona"],
                                         codex_model=model, codex_effort=effort))
        return SuggestResponse(agents=agents)
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(502, "Invalid team suggestions. Please try again.") from exc


@router.post("/generate-persona", response_model=PersonaResponse)
async def generate_persona(req: PersonaRequest) -> PersonaResponse:
    if req.provider == "codex":
        await require_codex(req)
    content = await _chat(
        req=req,
        messages=[
            {
                "role": "system",
                "content": (
                    "You write high-signal personas for AI participants in structured deliberations. "
                    "Write personas that sound like real expert stances, not generic assistant copy. "
                    "Each persona must encode the participant's domain lens, priorities, decision criteria, "
                    "likely tensions, and contribution style. "
                    "Favor specificity and concrete reasoning. Avoid platitudes, self-reference, vague optimism, "
                    "and empty claims about collaboration. "
                    "The persona should push the agent to ground claims in its role's expertise, surface tradeoffs, "
                    "and respectfully challenge weak reasoning instead of repeating others. "
                    "Write in user language, in second person, as direct behavioral instructions. "
                    "Return only the persona text as a single compact paragraph of 3-5 sentences, with no markdown or labels."
                ),
            },
            {
                "role": "user",
                "content": (
                    "Create the persona for this participant. Make it clearly useful for the actual discussion, "
                    "including what this role should pay attention to, what kinds of tradeoffs it should emphasize, "
                    "and how it should engage with other participants when it agrees or disagrees.\n\n"
                    f"Discussion topic: {req.topic[:400]}\n"
                    f"Agent role: {req.role[:200]}"
                ),
            },
        ],
    )
    return PersonaResponse(persona=content)
