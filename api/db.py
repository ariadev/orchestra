from __future__ import annotations
import json
from pathlib import Path

import aiosqlite

DB_PATH = Path("orchestra.db")


async def init_db() -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS sessions (
                id          TEXT PRIMARY KEY,
                name        TEXT NOT NULL DEFAULT '',
                topic       TEXT NOT NULL,
                config      TEXT NOT NULL,
                events      TEXT NOT NULL DEFAULT '[]',
                status      TEXT NOT NULL DEFAULT 'done',
                created_at  TEXT NOT NULL
            )
        """)
        await db.commit()


async def save_session(
    session_id: str,
    topic: str,
    config: dict,
    raw_events: list[str],
    status: str,
    created_at: str,
) -> None:
    events = []
    for raw in raw_events:
        try:
            events.append(json.loads(raw))
        except Exception:
            pass

    # Naming is part of the framing turn for both providers, not a second API call.
    name = next((e['title'] for e in events if e.get('type') == 'facilitator_framing'
                 and e.get('title')), None) or _fallback_name(topic)
    joined = sum(e.get('type') == 'director' and e.get('action') == 'invited' for e in events)
    if joined:
        config = {**config, 'joined_count': joined}
    if events and events[-1].get("type") == "session_end":
        config = {**config, "completed_rounds": events[-1]["total_rounds"]}

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT OR REPLACE INTO sessions (id, name, topic, config, events, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (session_id, name, topic, json.dumps(config), json.dumps(events), status, created_at),
        )
        await db.commit()


async def list_sessions() -> list[dict]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT id, name, topic, config, status, created_at FROM sessions ORDER BY created_at DESC"
        ) as cursor:
            rows = await cursor.fetchall()

    result = []
    for row in rows:
        d = dict(row)
        cfg = json.loads(d["config"])
        result.append({
            "id": d["id"],
            "name": d["name"],
            "topic": d["topic"],
            "status": d["status"],
            "created_at": d["created_at"],
            "language": cfg.get("language"),
            "agent_count": len(cfg.get("agents", [])) + cfg.get('joined_count', 0),
            "fork_round": cfg.get('branch', {}).get('round'),
            "discussion_rounds": cfg.get("completed_rounds", cfg.get("discussion_rounds", 0)),
            "output_type": cfg.get("output_type", "general"),
        })
    return result


async def get_session(session_id: str) -> dict | None:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT id, name, topic, config, events, status, created_at FROM sessions WHERE id = ?",
            (session_id,),
        ) as cursor:
            row = await cursor.fetchone()

    if not row:
        return None
    d = dict(row)
    return {
        "id": d["id"],
        "name": d["name"],
        "topic": d["topic"],
        "config": json.loads(d["config"]),
        "events": json.loads(d["events"]),
        "status": d["status"],
        "created_at": d["created_at"],
    }


async def delete_session(session_id: str) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
        await db.commit()
        return cursor.rowcount > 0


def _fallback_name(topic: str) -> str:
    words = topic.strip().split()
    return " ".join(words[:5]) if words else "Untitled session"


async def complete_synthesis(saved: dict, completion: list[dict]) -> bool:
    """Replace just a terminal error, never resurrect a deleted or completed session."""
    if ([e['type'] for e in completion] != ['synthesis', 'session_end']
            or not completion[0]['deliverable'].strip() or saved['events'][-1]['type'] != 'error'):
        raise ValueError('Incomplete synthesis')
    config = {**saved['config'], 'completed_rounds': completion[-1]['total_rounds']}
    updated = saved['events'][:-1] + completion
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "UPDATE sessions SET events=?, config=?, status='done' WHERE id=? AND status='error' AND events=?",
            (json.dumps(updated), json.dumps(config), saved['id'], json.dumps(saved['events'])),
        )
        await db.commit()
        return cursor.rowcount == 1
