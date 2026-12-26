import { useEffect, useRef, useState } from 'react'
import { openEventStream } from '@/shared/api/request'
import type {
  UiRecordedLiveFrame,
  UiRecordedLivePhaseEvent,
  UiRecordedLiveSnapshot,
  UiRecordedLiveStep,
} from '../api/uiRecordedLive.contract'

export type LiveConnectionState = 'connecting' | 'live' | 'reconnecting' | 'unavailable' | 'completed'

const STREAM_SILENCE_TIMEOUT = 25_000
const MAX_STEPS = 120

function mergeLiveStep(steps: UiRecordedLiveStep[], incoming: UiRecordedLiveStep): UiRecordedLiveStep[] {
  const next = steps.slice()
  for (let i = next.length - 1; i >= 0; i -= 1) {
    const item = next[i]
    if (
      item.phase === incoming.phase &&
      item.functionCaseId === incoming.functionCaseId &&
      (item.repairRound ?? 0) === (incoming.repairRound ?? 0) &&
      item.stepOrder === incoming.stepOrder
    ) {
      next[i] = { ...item, ...incoming }
      return next.slice(-MAX_STEPS)
    }
  }
  next.push(incoming)
  return next.slice(-MAX_STEPS)
}

function parseSseBlock(block: string): { event: string; data: string } | null {
  let event = 'message'
  const dataLines: string[] = []
  for (const line of block.split('\n')) {
    if (!line || line.startsWith(':')) continue
    if (line.startsWith('event:')) event = line.slice(6).trim()
    else if (line.startsWith('data:')) dataLines.push(line.slice(5).trimStart())
  }
  return dataLines.length ? { event, data: dataLines.join('\n') } : null
}

function reducePhase(
  prev: UiRecordedLiveSnapshot | null,
  attemptId: string,
  phase: UiRecordedLivePhaseEvent,
): UiRecordedLiveSnapshot {
  const base: UiRecordedLiveSnapshot = prev ?? {
    attemptId,
    active: true,
    phase: phase.phase,
    caseIndex: 0,
    totalCases: 0,
    functionCaseId: '',
    functionCaseTitle: '',
    repairRound: 0,
    steps: [],
  }
  const clearStep = phase.phase === 'launching' || phase.phase === 'replaying' || phase.phase === 'repairing'
  return {
    ...base,
    phase: phase.phase,
    caseIndex: phase.caseIndex,
    totalCases: phase.totalCases,
    functionCaseId: phase.functionCaseId,
    functionCaseTitle: phase.functionCaseTitle,
    repairRound: phase.repairRound,
    message: phase.message,
    activeStep: clearStep ? null : base.activeStep ?? null,
  }
}

function reduceStep(
  prev: UiRecordedLiveSnapshot | null,
  attemptId: string,
  step: UiRecordedLiveStep,
): UiRecordedLiveSnapshot {
  const base: UiRecordedLiveSnapshot = prev ?? {
    attemptId,
    active: true,
    phase: step.phase,
    caseIndex: 0,
    totalCases: 0,
    functionCaseId: step.functionCaseId,
    functionCaseTitle: '',
    repairRound: 0,
    steps: [],
  }
  return {
    ...base,
    activeStep: step,
    viewport: step.viewport ?? base.viewport,
    steps: mergeLiveStep(base.steps, step),
  }
}

export function useUiRecordedLiveStream({
  requirementId,
  attemptId,
  enabled,
  paused,
  onCompleted,
}: {
  requirementId: string
  attemptId: string
  enabled: boolean
  paused: boolean
  onCompleted?: () => void
}) {
  const [connection, setConnection] = useState<LiveConnectionState>('connecting')
  const [snapshot, setSnapshot] = useState<UiRecordedLiveSnapshot | null>(null)
  const [visibleFrame, setVisibleFrame] = useState<UiRecordedLiveFrame | null>(null)
  const [visibleActiveStep, setVisibleActiveStep] = useState<UiRecordedLiveStep | null>(null)
  const latestFrameRef = useRef<UiRecordedLiveFrame | null>(null)
  const latestActiveStepRef = useRef<UiRecordedLiveStep | null>(null)
  const pausedRef = useRef(paused)
  const onCompletedRef = useRef(onCompleted)

  useEffect(() => {
    onCompletedRef.current = onCompleted
  }, [onCompleted])

  useEffect(() => {
    pausedRef.current = paused
    if (!paused) {
      if (latestFrameRef.current) setVisibleFrame(latestFrameRef.current)
      setVisibleActiveStep(latestActiveStepRef.current)
    }
  }, [paused])

  useEffect(() => {
    if (!enabled || !requirementId || !attemptId) return
    const controller = new AbortController()
    let retryTimer: ReturnType<typeof setTimeout> | undefined
    let stopped = false
    let retryMs = 3000

    latestFrameRef.current = null
    latestActiveStepRef.current = null
    setSnapshot(null)
    setVisibleFrame(null)
    setVisibleActiveStep(null)
    setConnection('connecting')

    const applyFrame = (frame: UiRecordedLiveFrame) => {
      latestFrameRef.current = frame
      if (!pausedRef.current) setVisibleFrame(frame)
      if (frame.currentUrl) setSnapshot(prev => (prev ? { ...prev, currentUrl: frame.currentUrl } : prev))
    }

    const applyActiveStep = (step: UiRecordedLiveStep | null) => {
      latestActiveStepRef.current = step
      if (!pausedRef.current) setVisibleActiveStep(step)
    }

    const handleParsed = (event: string, rawData: string): boolean => {
      try {
        const payload = JSON.parse(rawData)
        if (event === 'snapshot') {
          const next = payload as UiRecordedLiveSnapshot
          setSnapshot(next)
          applyActiveStep(next.activeStep ?? null)
          if (next.frame) applyFrame(next.frame)
        } else if (event === 'phase') {
          const phase = payload as UiRecordedLivePhaseEvent
          if (phase.phase === 'launching' || phase.phase === 'replaying' || phase.phase === 'repairing') {
            applyActiveStep(null)
          }
          setSnapshot(prev => reducePhase(prev, attemptId, phase))
        } else if (event === 'step') {
          const step = payload as UiRecordedLiveStep
          applyActiveStep(step)
          setSnapshot(prev => reduceStep(prev, attemptId, step))
        } else if (event === 'frame') {
          applyFrame(payload as UiRecordedLiveFrame)
        } else if (event === 'completed') {
          stopped = true
          setConnection('completed')
          setSnapshot(prev => (prev ? { ...prev, active: false } : prev))
          onCompletedRef.current?.()
          return true
        }
      } catch {
        // Ignore malformed payloads.
      }
      return false
    }

    async function connect() {
      const conn = new AbortController()
      const abortConn = () => conn.abort()
      controller.signal.addEventListener('abort', abortConn, { once: true })
      let silenceTimer: ReturnType<typeof setTimeout> | undefined
      const bumpSilence = () => {
        if (silenceTimer) clearTimeout(silenceTimer)
        silenceTimer = setTimeout(abortConn, STREAM_SILENCE_TIMEOUT)
      }
      try {
        bumpSilence()
        const url = `/v1/requirements/${encodeURIComponent(requirementId)}/generation/ui/recorded-runs/${encodeURIComponent(attemptId)}/live-stream`
        const response = await openEventStream(url, conn.signal)
        if (response.status === 404 || response.status === 503) {
          setConnection('unavailable')
          return
        }
        if (!response.ok || !response.body) throw new Error('stream failed')
        setConnection('live')
        retryMs = 3000
        const reader = response.body.getReader()
        const decoder = new TextDecoder()
        let buffer = ''
        try {
          while (!stopped) {
            const { value, done } = await reader.read()
            if (done) break
            bumpSilence()
            buffer = (buffer + decoder.decode(value, { stream: true })).replace(/\r\n/g, '\n')
            let sep = buffer.indexOf('\n\n')
            while (sep >= 0) {
              const parsed = parseSseBlock(buffer.slice(0, sep))
              buffer = buffer.slice(sep + 2)
              if (parsed && handleParsed(parsed.event, parsed.data)) return
              sep = buffer.indexOf('\n\n')
            }
          }
        } finally {
          reader.releaseLock()
        }
      } catch {
        // Reconnect with backoff while attempt stays active.
      } finally {
        if (silenceTimer) clearTimeout(silenceTimer)
        controller.signal.removeEventListener('abort', abortConn)
        if (!stopped) {
          setConnection(prev => (prev === 'unavailable' ? 'unavailable' : 'reconnecting'))
          retryTimer = setTimeout(() => { void connect() }, retryMs)
          retryMs = Math.min(retryMs * 2, 15_000)
        }
      }
    }

    void connect()
    return () => {
      stopped = true
      controller.abort()
      if (retryTimer) clearTimeout(retryTimer)
    }
  }, [enabled, requirementId, attemptId])

  return { connection, snapshot, frame: visibleFrame, activeStep: visibleActiveStep }
}
