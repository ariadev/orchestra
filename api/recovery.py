"""Rebuild synthesis inputs from a failed Codex discussion, without replaying model turns."""
import asyncio
import json

from api import db, runner
from codex_session import CodexSession
from interventions import Controls
from nodes.synthesis import synthesis_node


_retrying: set[str] = set()


def _restore(saved: dict, inbox: Controls) -> dict:
    config, history = saved['config'], saved['events']
    if (saved['status'] != 'error' or config.get('provider') != 'codex' or len(history) < 3
            or history[-1]['type'] != 'error'):
        raise ValueError('Not a failed Codex session.')
    last = history[-2]
    # Older sessions did not emit a review event at the round limit.
    if not ((last['type'] == 'review' and last['decision'] == 'synthesize') or
            (last['type'] == 'round_extraction' and last['round'] == config['discussion_rounds'])):
        raise ValueError('The discussion did not reach synthesis.')
    state = dict(**config, agents_config=config['agents'], session_id=saved['id'],
                 current_round=last['round'], responses=[], clarification_history=[],
                 votes=[], decision_log=[], open_items=[])
    for event in history:
        match event['type']:
            case 'facilitator_framing':
                state['framing'] = event
            case 'tool_activity' if event['status'] != 'started':
                state.setdefault('tool_log', []).append(event)
            case 'agent_response':
                state['responses'].append(dict(event, agent_name=event['agent']))
            case 'clarification_answer':
                state['clarification_history'].append(event)
            case 'round_extraction':
                state['decision_log'].extend(event['decisions_added'])
                state['open_items'] = event['open_items']
            case 'intervention' if event['kind'] != 'vote':
                inbox.inputs.append((event['kind'], event['text']))
                if event['kind'] == 'constraint':
                    state['decision_log'].clear()
            case 'vote_result':
                state['votes'].append({'round': event['round'], 'ballots': event['ballots']})
    state['log_version'] = len(inbox.inputs)
    if 'framing' not in state or not state['responses']:
        raise ValueError('Saved discussion is incomplete.')
    return state


async def retry_synthesis(session_id: str) -> list[dict]:
    if session_id in _retrying or runner.session_exists(session_id):
        raise ValueError('Session is still active.')
    _retrying.add(session_id)
    try:
        saved = await db.get_session(session_id)
        if not saved:
            raise ValueError('Saved session unavailable. Please reopen it from history.')
        inbox = Controls()
        state = _restore(saved, inbox)
        queue = asyncio.Queue()
        codex = CodexSession()
        try:
            session = dict(queue=queue, controls=inbox, codex=codex,
                           usage=saved['events'][-1].get('usage', {}).copy())
            ctx = runner._session_context(session, asyncio.get_running_loop())
            await asyncio.to_thread(ctx.run, synthesis_node, state)
            # The worker schedules each event via call_soon_threadsafe. Even if it
            # has finished, the loop may not have processed those callbacks yet.
            async with asyncio.timeout(5):
                completion = [json.loads(await queue.get()) for _ in range(2)]
        finally:
            await codex.close()
        if not await db.complete_synthesis(saved, completion):
            raise ValueError('Saved session changed. Please reopen it from history.')
        return completion
    finally:
        _retrying.discard(session_id)
