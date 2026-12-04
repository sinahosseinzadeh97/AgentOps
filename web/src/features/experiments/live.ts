import { useEffect, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import type { components } from '../../api-types'
import { API_URL } from '../../shared/api'

type LifecycleEvent = components['schemas']['EventOut']

function parseData(data: unknown): unknown {
  if (typeof data !== 'string') return null
  try { return JSON.parse(data) } catch { return null }
}

function isLifecycle(value: unknown): value is LifecycleEvent {
  return typeof value === 'object' && value !== null &&
    'id' in value && typeof value.id === 'number' && Number.isInteger(value.id) &&
    'attempt_id' in value && typeof value.attempt_id === 'string' &&
    'try_no' in value && typeof value.try_no === 'number' && Number.isInteger(value.try_no) &&
    'event' in value && typeof value.event === 'string' &&
    'at' in value && typeof value.at === 'string'
}

export function useExperimentEvents(experimentId: string, isRunning: boolean): Record<string, LifecycleEvent> {
  const queryClient = useQueryClient()
  const [latest, setLatest] = useState<{ id: string; events: Record<string, LifecycleEvent> }>({ id: experimentId, events: {} })
  useEffect(() => {
    if (!isRunning) return
    const source = new EventSource(`${API_URL}/experiments/${encodeURIComponent(experimentId)}/events`)
    let active = true
    function invalidate(): void {
      // The stream replays every event when it connects: never start a second fetch while one is under way.
      void queryClient.invalidateQueries({ queryKey: ['experiment', experimentId] }, { cancelRefetch: false })
    }
    source.addEventListener('lifecycle', (message) => {
      const event = parseData(message.data)
      if (!active || !isLifecycle(event)) return
      setLatest((current) => {
        const events = current.id === experimentId ? current.events : {}
        if (events[event.attempt_id]?.id >= event.id) return current
        return { id: experimentId, events: { ...events, [event.attempt_id]: event } }
      })
      invalidate()
    })
    source.addEventListener('end', (message) => {
      const end = parseData(message.data)
      if (!active || typeof end !== 'object' || end === null || !('state' in end) || typeof end.state !== 'string') return
      invalidate()
      active = false
      source.close()
    })
    return () => { active = false; source.close() }
  }, [experimentId, isRunning, queryClient])
  return latest.id === experimentId ? latest.events : {}
}

const PHASES: Record<string, string> = {
  start: 'starting', 'environment-start': 'building the environment', 'agent-start': 'agent working',
  'agent-end': 'agent done', 'verification-start': 'verifying', end: 'trial ended', requeued: 'queued again',
}

export const phaseLabel = (event: string): string => Object.hasOwn(PHASES, event) ? PHASES[event] : event
