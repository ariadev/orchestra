from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from api import db, runner
from api.branching import fork

router = APIRouter(prefix='/sessions', tags=['sessions'])


class BranchRequest(BaseModel):
    round: int = Field(strict=True, ge=1)
    direction: str = Field(default='', max_length=1500)


@router.post('/{session_id}/branch', status_code=202)
async def branch(session_id: str, req: BranchRequest) -> dict:
    parent = runner.live_snapshot(session_id) or await db.get_session(session_id)
    if not parent:
        raise HTTPException(404, 'Session not found.')
    try:
        config, prefix = fork(session_id, parent, req.round, req.direction)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    child_id, _ = runner.create_session()
    await runner.start_session(child_id, config, prefix=prefix)
    return dict(session_id=child_id, config=config)
