"""Reconstruct a fresh discussion checkpoint from public, completed turns only."""
from copy import deepcopy

import events
from interventions import Controls


def fork(parent_id: str, parent: dict, number: int, direction: str) -> tuple[dict, list[dict]]:
    history = parent['events']
    end = next((i + 1 for i, e in enumerate(history)
                if e['type'] == 'round_extraction' and e['round'] == number), None)
    if end is None:
        raise ValueError('Choose a completed round.')
    # Include ballots already published at this boundary, never the decision to
    # synthesize or any subsequent organizer input, draft or model turn.
    if end < len(history) and history[end]['type'] == 'vote_result' and history[end]['round'] == number:
        end += 1
    prefix = deepcopy(history[:end])
    if not any(e['type'] == 'facilitator_framing' for e in prefix):
        raise ValueError('Missing discussion framing.')
    config = deepcopy(parent['config'])
    config.pop('completed_rounds', None)
    config.pop('joined_count', None)
    config.pop('documents', None)
    config.get('tools', {}).pop('documents', None)
    config['branch'] = dict(parent_session_id=parent_id, round=number, direction=direction.strip())
    config['discussion_rounds'] = max(number + 1, min(5, config['discussion_rounds']))
    return config, prefix


def restore(prefix: list[dict], state: dict, inbox: Controls) -> None:
    """Replay into the child stream without charging historical model usage."""
    inputs = []
    roster = Controls()
    invited = set()
    for event in prefix:
        match event['type']:
            case 'session_start':
                continue
            case 'director' if event['action'] != 'skipped':
                # Reuse join's persona/model rules and event, never pending commands.
                if event['action'] == 'invited':
                    invited.add(event['name'].casefold())
                    roster.invites.append((event['name'], event['role']))
                    state['agents_config'] = roster.join(state['agents_config'], event['round'])
                continue
            case 'facilitator_framing':
                state['framing'] = event
            case 'agent_response':
                state['responses'].append(dict(event, agent_name=event['agent']))
            case 'clarification_answer':
                state['clarification_history'].append(dict(event, agent_name=event['agent']))
            case 'tool_activity' if event['status'] != 'started':
                state['tool_log'].append(event)
            case 'intervention' if event['kind'] != 'vote':
                inputs.append((event['kind'], event['text']))
                if event['kind'] == 'constraint':
                    state['decision_log'].clear()
            case 'vote_result':
                state['votes'].append(dict(round=event['round'], ballots=event['ballots']))
            case 'round_extraction':
                state['current_round'] = event['round']
                state['round_summaries'].append(event)
                state['decision_log'].extend(event['decisions_added'])
                state['open_items'] = event['open_items']
        event.pop('usage', None)
        if 'tokens' in event:
            event['tokens'] = 0
        events._emit(event)
    state['log_version'] = len(inputs)
    with inbox.lock:
        inbox.invited.update(invited)
        inbox.inputs[:0] = inputs
