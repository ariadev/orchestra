import type { SessionEvent } from '../types'

export interface AnswerDelta {
  type: 'answer_delta'
  stage: 'agent' | 'synthesis' | 'framing'
  agent: string
  delta: string
}

export type Preview = Pick<AnswerDelta, 'stage' | 'agent'> & { text: string }

export function nextPreview(current: Preview | null, event: SessionEvent | AnswerDelta): Preview | null {
  switch (event.type) {
    case 'answer_delta': {
      const { stage, agent, delta } = event
      if (!delta) return current
      const previous = current?.stage === stage && current.agent === agent ? current.text : ''
      return { stage, agent, text: previous + delta }
    }
    case 'tool_activity':
    case 'director':
    case 'intervention':
      return current
    default:
      // Completed answers, turn boundaries and terminal events supersede partial text.
      return null
  }
}
