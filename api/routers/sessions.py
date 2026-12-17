from __future__ import annotations
import asyncio
import os
from tools.evidence import unpack
from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from api.schemas import SessionRequest, SessionResponse, ClarifyRequest, InterventionRequest
from api import runner, db, recovery
from codex_provider import CodexError
from api.codex import require_codex

router = APIRouter(prefix="/sessions", tags=["sessions"])


@router.post("", response_model=SessionResponse, status_code=202)
async def create_session(req: SessionRequest) -> SessionResponse:
    if req.provider == "codex":
        catalog = await require_codex(req)
        for agent in req.agents:
            catalog.resolve(agent, req)
    elif not os.getenv("OPENAI_API_KEY"):
        raise HTTPException(status_code=503, detail="Choose Codex in Settings or configure OPENAI_API_KEY.")
    config = req.model_dump()
    uploads = config['tools'].pop('documents')
    if req.tools.enabled:
        if req.tools.web and not os.getenv('TAVILY_API_KEY', '').strip():
            raise HTTPException(status_code=503, detail='Configure TAVILY_API_KEY or turn off web access.')
        try:
            config['documents'] = await asyncio.to_thread(unpack, uploads)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    session_id, _ = runner.create_session()
    await runner.start_session(session_id, config)
    return SessionResponse(session_id=session_id)


@router.post("/{session_id}/intervene", status_code=202)
async def intervene(session_id: str, req: InterventionRequest) -> dict:
    if not runner.session_exists(session_id):
        raise HTTPException(status_code=404, detail="session not found")
    if not runner.intervene(session_id, req.kind, req.text):
        raise HTTPException(status_code=409, detail="Discussion closed or vote already pending.")
    return {"status": "accepted"}


@router.post("/{session_id}/clarify", status_code=202)
async def clarify_session(session_id: str, req: ClarifyRequest) -> dict:
    """Submit a clarification answer to resume a paused deliberation graph."""
    if not runner.session_exists(session_id):
        raise HTTPException(status_code=404, detail="session not found")
    if not runner.session_is_interrupted(session_id):
        raise HTTPException(status_code=400, detail="session is not waiting for clarification")
    await runner.resume_session(session_id, req.answer)
    return {"status": "resumed"}


@router.get("")
async def list_sessions() -> list[dict]:
    return await db.list_sessions()


@router.get("/{session_id}")
async def get_session(session_id: str) -> dict:
    session = await db.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="session not found")
    return session


@router.delete("/{session_id}", status_code=204)
async def delete_session(session_id: str) -> None:
    found = await db.delete_session(session_id)
    if not found:
        raise HTTPException(status_code=404, detail="session not found")


@router.get("/{session_id}/events")
async def get_session_events(session_id: str) -> StreamingResponse:
    if not runner.session_exists(session_id):
        raise HTTPException(status_code=404, detail="session not found")

    return StreamingResponse(
        runner.stream_session(session_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post('/{session_id}/retry-synthesis')
async def retry_synthesis(session_id: str) -> list[dict]:
    try:
        return await recovery.retry_synthesis(session_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except CodexError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
