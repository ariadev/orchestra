"""Live meeting controls. A director pause never answers a clarification."""
import asyncio
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from api import runner

router = APIRouter(prefix='/sessions', tags=['director'])


class Direction(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    action: Literal['pause', 'resume', 'skip', 'invite']
    name: str = Field(default='', max_length=80)
    role: str = Field(default='', max_length=160)

    @model_validator(mode='after')
    def validate_expert(self):
        if self.action == 'invite' and not (self.name and self.role):
            raise ValueError('Provide an expert name and role.')
        return self


@router.post('/{session_id}/director', status_code=202)
async def direct(session_id: str, req: Direction) -> dict:
    session = runner._sessions.get(session_id)
    if not session:
        raise HTTPException(404, 'Session not found.')
    if not session['config']:
        raise HTTPException(409, 'Session has not started.')
    ctx = runner._session_context(session, asyncio.get_running_loop())
    try:
        ctx.run(session['controls'].direct, req.action, session['config']['agents'], req.name, req.role)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    if req.action == 'resume':
        await runner.resume_session(session_id, 'resume')
    return {'status': 'accepted'}
