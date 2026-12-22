import { useEffect, useRef, useState, type RefObject } from 'react'
import type { StageRunPromptOptions, useStageRunPrompt } from '../components/StageRunModal'
import type { ExecutionConfigResult } from './useExecutionConfig'
import type { QueryClient } from '@tanstack/react-query'
import {
  interfaceConfigApi,
  type ConfigRunBase,
  type InterfaceConfigAttempt,
  type InterfaceConfigCandidate,
  type InterfaceConfigCurrent,
  type LegacySource,
} from '../api/interfaceConfig.api'
import { configCurrentKey, configDetailKey, configErrorLabel } from './useInterfaceConfig'

export type GenerateRequest =
  | { mode: 'rematch' }
  | { mode: 'legacy'; legacySource: LegacySource; legacyPage?: number; legacyPageSize?: number }
  | { mode: 'empty_fallback'; retryAttemptId: string }
  | { mode: 'retry'; retryAttemptId: string }

export type RunSnapshot = {
  mode: GenerateRequest['mode']
  retryAttemptId?: string
  requirementId: string
  viewKey: string
  isCurrentView: boolean
  shownId?: string | null
  currentToken?: string
  seedToken?: string
  legacyPage?: number
  legacyPageSize?: number
  base?: ConfigRunBase
  invalidated: boolean
}

export type LatestViewState = {
  requirementId: string
  viewKey: string
  isCurrentView: boolean
  base?: ConfigRunBase
  attempt?: InterfaceConfigAttempt | null
  running: boolean
  readError: unknown
  writable: boolean
}

type RunBodyPayload = { base?: ConfigRunBase; retryAttemptId?: never } | { retryAttemptId: string; base?: never }
export type RunBodyResolution =
  | { kind: 'ok'; body: RunBodyPayload }
  | { kind: 'error'; message: string }
  | { kind: 'aborted' }

function syncBaseFresh(client: QueryClient, latest: LatestViewState, clicked: RunSnapshot): RunBodyResolution {
  if (latest.requirementId !== clicked.requirementId || latest.readError || latest.viewKey !== clicked.viewKey) {
    return { kind: 'error', message: '配置版本已变化，请复核后重试。' }
  }
  if (latest.running) return { kind: 'error', message: '已有匹配在运行，等待本次运行完成即可。' }
  const current = client.getQueryData<InterfaceConfigCurrent>(configCurrentKey(clicked.requirementId))
  if (clicked.base?.kind === 'current') {
    const fresh = Boolean(current) && current?.candidateId === clicked.shownId &&
      current?.currentToken === clicked.base.expectedCurrentToken &&
      Boolean(current?.invalidatedAt) === clicked.invalidated
    return fresh ? { kind: 'ok', body: { base: clicked.base } } : { kind: 'error', message: '配置版本已变化，请复核后重试。' }
  }
  if (clicked.base?.kind === 'candidate') {
    const detail = client.getQueryData<InterfaceConfigCandidate>(configDetailKey(clicked.requirementId, clicked.base.candidateId))
    const fresh = current?.candidateId !== clicked.base.candidateId && (
      !detail || (detail.candidateToken === clicked.base.expectedCandidateToken && detail.currentAttemptId === clicked.base.expectedAttemptId)
    )
    return fresh ? { kind: 'ok', body: { base: clicked.base } } : { kind: 'error', message: '配置版本已变化，请复核后重试。' }
  }
  return { kind: 'error', message: '配置版本已变化，请复核后重试。' }
}

async function resolveEmptySlotRun(
  client: QueryClient,
  latestRef: RefObject<LatestViewState>,
  clicked: RunSnapshot,
  signal: AbortSignal,
): Promise<RunBodyResolution> {
  const key = configCurrentKey(clicked.requirementId)
  const cancelCurrent = () => { void client.cancelQueries({ queryKey: key, exact: true }) }
  await client.cancelQueries({ queryKey: key, exact: true })
  if (signal.aborted) return { kind: 'aborted' }
  signal.addEventListener('abort', cancelCurrent, { once: true })
  let latestCurrent: InterfaceConfigCurrent
  try {
    latestCurrent = await client.fetchQuery({
      queryKey: key,
      queryFn: ({ signal: querySignal }) => interfaceConfigApi.current(clicked.requirementId, querySignal),
      staleTime: 0,
    })
  } finally {
    signal.removeEventListener('abort', cancelCurrent)
  }
  if (signal.aborted) return { kind: 'aborted' }
  const latest = latestRef.current
  if (latest.requirementId !== clicked.requirementId || !latest.isCurrentView) {
    return { kind: 'error', message: '配置版本已变化，请复核后重试。' }
  }
  if (latestCurrent.active || latest.running) return { kind: 'error', message: '已有匹配在运行，等待本次运行完成即可。' }
  if (!latestCurrent.capabilities?.unifiedEnabled || !latestCurrent.capabilities?.matchEnabled) {
    return { kind: 'error', message: '自动捕获暂未启用；可从项目接口库手动添加，或请联系管理员开启自动捕获。' }
  }
  if (latestCurrent.legacySourceState === 'ambiguous' || latestCurrent.autoCaptureBlockedReason === 'ambiguous_legacy_source') {
    return { kind: 'error', message: '存在多份历史接口配置，请先明确选择一份历史来源，或从空新建候选后再重新匹配。' }
  }
  if (latestCurrent.candidateId || latestCurrent.legacySeed) {
    return { kind: 'error', message: '配置版本已变化，请复核后重试。' }
  }
  if (clicked.mode === 'empty_fallback') {
    if (latest.attempt && latest.attempt.attemptId !== clicked.retryAttemptId) {
      return { kind: 'error', message: '配置版本已变化，请复核后重试。' }
    }
    return { kind: 'ok', body: { retryAttemptId: clicked.retryAttemptId! } }
  }
  if (clicked.currentToken && clicked.currentToken !== 'uninitialized' && latestCurrent.currentToken !== clicked.currentToken) {
    return { kind: 'error', message: '配置版本已变化，请复核后重试。' }
  }
  const token = latestCurrent.currentToken?.trim()
  return { kind: 'ok', body: token ? { base: { kind: 'current', expectedCurrentToken: token } } : {} }
}

function matchesLegacyIdentity(
  item: { kind: 'manual_task' | 'confirmed_match'; taskId: string; confirmationId?: string | null; seedToken: string } | null | undefined,
  source: LegacySource,
) {
  if (!item || item.kind !== source.kind || item.seedToken !== source.expectedSeedToken) return false
  return source.kind === 'manual_task'
    ? item.taskId === source.taskId
    : item.confirmationId === source.confirmationId
}

async function resolveLegacySourceRun(
  client: QueryClient,
  latestRef: RefObject<LatestViewState>,
  clicked: RunSnapshot,
  signal: AbortSignal,
): Promise<RunBodyResolution> {
  if (clicked.base?.kind !== 'legacy') return { kind: 'error', message: '配置版本已变化，请复核后重试。' }
  const currentKey = configCurrentKey(clicked.requirementId)
  const cancelCurrent = () => { void client.cancelQueries({ queryKey: currentKey, exact: true }) }
  await client.cancelQueries({ queryKey: currentKey, exact: true })
  if (signal.aborted) return { kind: 'aborted' }
  signal.addEventListener('abort', cancelCurrent, { once: true })
  let latestCurrent: InterfaceConfigCurrent
  try {
    latestCurrent = await client.fetchQuery({
      queryKey: currentKey,
      queryFn: ({ signal: querySignal }) => interfaceConfigApi.current(clicked.requirementId, querySignal),
      staleTime: 0,
    })
  } finally {
    signal.removeEventListener('abort', cancelCurrent)
  }
  if (signal.aborted) return { kind: 'aborted' }
  const latest = latestRef.current
  if (latest.requirementId !== clicked.requirementId || latest.readError) {
    return { kind: 'error', message: '配置版本已变化，请复核后重试。' }
  }
  if (latestCurrent.active || latest.running) return { kind: 'error', message: '已有匹配在运行，等待本次运行完成即可。' }
  if (!latestCurrent.capabilities?.unifiedEnabled || !latestCurrent.capabilities?.matchEnabled) {
    return { kind: 'error', message: '自动捕获暂未启用；可从项目接口库手动添加，或请联系管理员开启自动捕获。' }
  }
  if (clicked.mode === 'rematch') {
    if (latest.viewKey !== clicked.viewKey || latestCurrent.candidateId || !matchesLegacyIdentity(latestCurrent.legacySeed, clicked.base.legacySource)) {
      return { kind: 'error', message: '所选历史来源或令牌已变化，请刷新后复核重试。' }
    }
    return { kind: 'ok', body: { base: clicked.base } }
  }
  const page = clicked.legacyPage ?? 1
  const pageSize = clicked.legacyPageSize ?? 20
  const sourcesKey = ['interfaceConfig', clicked.requirementId, 'legacySources', page, pageSize] as const
  const cancelSources = () => { void client.cancelQueries({ queryKey: sourcesKey, exact: true }) }
  await client.cancelQueries({ queryKey: sourcesKey, exact: true })
  if (signal.aborted) return { kind: 'aborted' }
  signal.addEventListener('abort', cancelSources, { once: true })
  try {
    const latestList = await client.fetchQuery({
      queryKey: sourcesKey,
      queryFn: ({ signal: querySignal }) => interfaceConfigApi.legacySources(clicked.requirementId, page, pageSize, querySignal),
      staleTime: 0,
    })
    if (signal.aborted) return { kind: 'aborted' }
    const fresh = latestList.items.some(item => matchesLegacyIdentity(item, clicked.base!.kind === 'legacy' ? clicked.base!.legacySource : clicked.base as never))
    return fresh ? { kind: 'ok', body: { base: clicked.base } } : { kind: 'error', message: '所选历史来源或令牌已变化，请刷新后复核重试。' }
  } finally {
    signal.removeEventListener('abort', cancelSources)
  }
}

export async function resolveRunBody(
  client: QueryClient,
  latestRef: RefObject<LatestViewState>,
  clicked: RunSnapshot,
  signal: AbortSignal,
): Promise<RunBodyResolution> {
  if (signal.aborted) return { kind: 'aborted' }
  const latest = latestRef.current
  if (clicked.mode === 'retry') {
    if (latest.requirementId !== clicked.requirementId) return { kind: 'error', message: '配置版本已变化，请复核后重试。' }
    if (latest.running) return { kind: 'error', message: '已有匹配在运行，等待本次运行完成即可。' }
    if (latest.attempt && latest.attempt.attemptId === clicked.retryAttemptId && !['failed', 'empty'].includes(latest.attempt.status)) {
      return { kind: 'error', message: '该次匹配状态已变化，请刷新后重试。' }
    }
    return { kind: 'ok', body: { retryAttemptId: clicked.retryAttemptId! } }
  }
  if (clicked.mode === 'legacy' || clicked.base?.kind === 'legacy') {
    return resolveLegacySourceRun(client, latestRef, clicked, signal)
  }
  if (clicked.mode === 'empty_fallback' || (clicked.isCurrentView && !clicked.shownId && !clicked.seedToken)) {
    return resolveEmptySlotRun(client, latestRef, clicked, signal)
  }
  return syncBaseFresh(client, latest, clicked)
}

export const retryExtractionOptions: StageRunPromptOptions = { title: '重试接口配置提取', okText: '开始提取', showInstruction: true }

export function useConnectionSession({
  open, chooseConnection, saveOpen, mounted, setLocalError,
}: {
  open: boolean
  chooseConnection: ReturnType<typeof useStageRunPrompt>['prompt']
  saveOpen: RefObject<boolean>
  mounted: RefObject<boolean>
  setLocalError: (value?: string) => void
}) {
  const [choosing, setChoosing] = useState(false)
  const [restoreTick, setRestoreTick] = useState(0)
  const choiceOpen = useRef(false)
  const sessionAbort = useRef<AbortController | null>(null)
  const triggerRef = useRef<HTMLElement | null>(null)
  const shouldRestoreFocus = useRef(false)

  useEffect(() => {
    if (!open) { sessionAbort.current?.abort(); sessionAbort.current = null }
  }, [open])

  useEffect(() => () => {
    sessionAbort.current?.abort()
    sessionAbort.current = null
  }, [])

  useEffect(() => {
    if (choosing || !shouldRestoreFocus.current) return
    shouldRestoreFocus.current = false
    const target = triggerRef.current
    triggerRef.current = null
    if (!target) return
    const restore = () => {
      if (!mounted.current || !target.isConnected || target.matches(':disabled') || target.closest('[hidden], [inert]')) return
      if (!document.activeElement || document.activeElement === document.body || !document.activeElement.isConnected) {
        target.focus()
      }
    }
    restore()
    const frame = requestAnimationFrame(restore)
    return () => cancelAnimationFrame(frame)
  }, [choosing, restoreTick, mounted])

  async function withConnection(
    action: (result: ExecutionConfigResult, signal: AbortSignal) => Promise<void>,
    options: StageRunPromptOptions = retryExtractionOptions,
  ) {
    if (choiceOpen.current || saveOpen.current) return
    const controller = new AbortController()
    choiceOpen.current = true
    sessionAbort.current = controller
    triggerRef.current = document.activeElement instanceof HTMLElement ? document.activeElement : null
    shouldRestoreFocus.current = false
    setLocalError(undefined)
    const disableTimer = window.setTimeout(() => {
      if (mounted.current && choiceOpen.current && sessionAbort.current === controller) setChoosing(true)
    }, 0)
    try {
      const result = await chooseConnection({ ...options, signal: controller.signal })
      if (!mounted.current || controller.signal.aborted) return
      window.clearTimeout(disableTimer)
      setChoosing(true)
      await action(result, controller.signal)
    } catch (reason) {
      shouldRestoreFocus.current = true
      if (mounted.current && !controller.signal.aborted) {
        setRestoreTick(value => value + 1)
        const message = configErrorLabel(reason)
        if (!['已取消操作', '已取消上一次操作', '页面已关闭'].includes(message)) setLocalError(message)
      }
    } finally {
      window.clearTimeout(disableTimer)
      if (sessionAbort.current === controller) sessionAbort.current = null
      choiceOpen.current = false
      if (mounted.current) setChoosing(false)
    }
  }

  return { choosing, choiceOpen, withConnection }
}
