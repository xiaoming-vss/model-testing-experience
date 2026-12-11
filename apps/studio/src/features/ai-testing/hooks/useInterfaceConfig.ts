import { useEffect, useState, useSyncExternalStore } from 'react'
import { useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { CANDIDATE_ACTIVE_POLL_INTERVAL, CANDIDATE_IDLE_POLL_INTERVAL } from '@/domain/runs/polling'
import { ApiError } from '@/shared/api/request'
import { usePaneActive } from '@/shared/ui/paneActivity'
import { randomId } from '@/shared/utils/crypto'
import { getErrorMessage } from '@/utils/format'
import {
  configErrorData, configExtractionTarget, interfaceConfigApi,
  type ConfigContinuationIdentity, type ConfigExtractionTarget, type ConfigRetryObservation,
  type InterfaceConfigAttempt, type InterfaceConfigCandidate, type InterfaceConfigCurrent,
} from '../api/interfaceConfig.api'

const rootKey = (requirementId: string) => ['interfaceConfig', requirementId] as const
export const configCurrentKey = (requirementId: string) => [...rootKey(requirementId), 'current'] as const
const adoptionKey = (requirementId: string) => [...rootKey(requirementId), 'acknowledgedAdoption'] as const
export const configDetailKey = (requirementId: string, id: string) => [...rootKey(requirementId), 'candidate', id] as const
export const configRemovalAttemptKey = (requirementId: string, actorId?: string) =>
  [...rootKey(requirementId), 'removalAttempt', actorId] as const
const pageSize = 20

export function readyConfigCandidate(client: QueryClient, requirementId: string, id: string) {
  const reading = client.getQueryState<InterfaceConfigCandidate>(configDetailKey(requirementId, id))
  if (reading?.status === 'success' && reading.fetchStatus === 'idle' && !reading.isInvalidated && reading.data?.candidateId === id) {
    return reading.data
  }
}

export function useConfigCandidateReady(requirementId: string, id?: string | null) {
  const client = useQueryClient()
  return useSyncExternalStore(
    listener => client.getQueryCache().subscribe(event => {
      if (event.type === 'updated' || event.type === 'removed') listener()
    }),
    () => !id || Boolean(readyConfigCandidate(client, requirementId, id)),
  )
}

export function refreshCurrentConfigExtraction(client: QueryClient, requirementId: string) {
  return Promise.all([
    client.invalidateQueries({ queryKey: configCurrentKey(requirementId) }),
    client.invalidateQueries({ queryKey: [...rootKey(requirementId), 'continuation'] }),
    client.invalidateQueries({ queryKey: ['apiMatchExtraction', requirementId] }),
  ])
}

type Args<K extends keyof typeof interfaceConfigApi> = Parameters<(typeof interfaceConfigApi)[K]>
type Command =
  | { kind: 'run'; body: Args<'run'>[1] }
  | { kind: 'create'; body: Args<'create'>[1] }
  | { kind: 'edit' | 'derive'; id: string; body: Args<'edit'>[2] }
  | { kind: 'adopt'; body: Args<'adopt'>[1] }
  | { kind: 'continueExtraction'; body: Args<'continueExtraction'>[1] }
type Pending = { command: Command; uncertain: boolean }
type Receipt =
  | { kind: 'run'; attemptId: string }
  | { kind: 'continueExtraction'; target: ConfigExtractionTarget }
  | { kind: 'create' | 'edit' | 'derive'; candidateId: string; candidateToken?: string; currentAttemptId?: string | null }
  | ({ kind: 'adopt' } & Awaited<ReturnType<typeof interfaceConfigApi.adopt>>)

type WithoutRequestId<T> = T extends { requestId: string } ? Omit<T, 'requestId'> : never
export type ConfigCommand = Command extends infer C ? C extends Command
  ? Omit<C, 'body'> & { body: WithoutRequestId<C['body']> }
  : never : never

const errorLabels: Record<string, string> = {
  stage_active: '已有匹配在运行，等待本次运行完成即可。',
  concurrent_change: '配置已被更新。已刷新最新版本，请复核后重试。',
  continuation_changed: '本次提取状态已变化。已刷新提取记录，请复核后重试。',
  candidate_frozen: '该候选已冻结。修改时将自动派生为新候选。',
  request_reused: '请求已用于其他操作，请复核当前版本后重试。',
  source_stale: '配置依据已更新，请复核后重试。',
  source_conflict: '配置依据与当前操作不一致，请复核后重试。',
  missing_material: '请先采用材料整理结果。',
  empty_repository_scope: '需求暂无可用关联仓库，请维护仓库关联后重新匹配，或从项目接口库手动添加。',
  api_interface_match_disabled: '自动捕获暂未启用；可从项目接口库手动添加，或请联系管理员开启自动捕获。',
  api_interface_config_disabled: '接口配置修改暂未启用，可查看已采用的版本。',
  interface_unavailable: '选集包含不可用接口，请移出不可用接口或联系管理员维护接口定义。',
  empty_interface_selection: '请至少保留一个可用接口后再采用。',
  ambiguous_legacy_source: '存在多份历史接口配置，请先明确选择一份历史来源，或从空新建候选后再重新匹配。',
  match_not_failed: '该次匹配状态已变化，请刷新后重试。',
}

export function configErrorLabel(error: unknown) {
  if (error instanceof ApiError && error.status === 403) return '当前账号无权执行此操作。'
  return errorLabels[configErrorData(error)?.reason ?? ''] ?? getErrorMessage(error)
}

export function useInterfaceConfigCurrent(requirementId: string, enabled = true, pollWhenActive = false) {
  const active = usePaneActive()
  return useQuery({
    queryKey: configCurrentKey(requirementId),
    queryFn: ({ signal }) => interfaceConfigApi.current(requirementId, signal),
    enabled: enabled && active && Boolean(requirementId), retry: false, refetchOnWindowFocus: true,
    refetchInterval: pollWhenActive
      ? query => active && !query.state.error && query.state.data?.active ? CANDIDATE_ACTIVE_POLL_INTERVAL : false
      : false,
  })
}

type AcknowledgedAdoption = ConfigContinuationIdentity & { previousToken: string }
const matchesCurrent = (source: ConfigContinuationIdentity, current?: InterfaceConfigCurrent) =>
  source.candidateId === current?.candidateId && source.contentToken === current.currentToken

export function isCurrentConfigSource(client: QueryClient, requirementId: string, source: ConfigContinuationIdentity) {
  const reading = client.getQueryState<InterfaceConfigCurrent>(configCurrentKey(requirementId))
  const expected = client.getQueryData<AcknowledgedAdoption | null>(adoptionKey(requirementId))
  return typeof source.candidateId === 'string' && Boolean(source.candidateId.trim()) &&
    typeof source.contentToken === 'string' && Boolean(source.contentToken.trim()) &&
    reading?.status === 'success' && reading.fetchStatus === 'idle' && !reading.isInvalidated &&
    matchesCurrent(source, reading.data) && (!expected || matchesCurrent(expected, reading.data))
}

function useAdoptionSync(requirementId: string, current: ReturnType<typeof useInterfaceConfigCurrent>) {
  const client = useQueryClient()
  const key = adoptionKey(requirementId)
  const expected = useQuery<AcknowledgedAdoption | null>({ queryKey: key, queryFn: () => null, enabled: false, gcTime: Infinity }).data
  const aligned = Boolean(expected && matchesCurrent(expected, current.data))
  useEffect(() => {
    if (!aligned) return
    client.setQueryData<AcknowledgedAdoption | null>(adoptionKey(requirementId), value => value === expected ? null : value)
  }, [aligned, client, expected, requirementId])

  async function acknowledge(source: ConfigContinuationIdentity, previousToken: string) {
    client.setQueryData<AcknowledgedAdoption>(key, { candidateId: source.candidateId, contentToken: source.contentToken, previousToken })
    await client.cancelQueries({ queryKey: configCurrentKey(requirementId), exact: true })
  }

  async function retry() {
    if (!expected) return
    await client.cancelQueries({ queryKey: configCurrentKey(requirementId), exact: true })
    const reading = await current.refetch()
    if (reading.isSuccess && reading.data === client.getQueryData(configCurrentKey(requirementId)) &&
      reading.data.currentToken !== expected.previousToken) {
      client.setQueryData<AcknowledgedAdoption | null>(key, value => value === expected ? null : value)
    }
  }
  return { awaitingAdoption: aligned ? undefined : expected ?? undefined, acknowledge, retry }
}

export function useConfigContinuation(requirementId: string, actorId?: string, identity?: ConfigContinuationIdentity, enabled = true) {
  const active = usePaneActive()
  return useQuery({
    queryKey: [...rootKey(requirementId), 'continuation', actorId, identity],
    queryFn: ({ signal }) => interfaceConfigApi.continuation(requirementId, identity, signal),
    enabled: enabled && active && Boolean(requirementId), retry: false, refetchOnWindowFocus: true,
  })
}

const refreshing = (attempt?: InterfaceConfigAttempt | null) => attempt?.status === 'queued' || attempt?.status === 'running'

export function useConfigCandidate(requirementId: string, candidateId: string | undefined, enabled: boolean) {
  const active = usePaneActive()
  return useQuery({
    queryKey: configDetailKey(requirementId, candidateId ?? ''),
    queryFn: () => interfaceConfigApi.detail(requirementId, candidateId!),
    enabled: enabled && active && Boolean(candidateId), retry: false,
  })
}

async function readReplacementExtraction(requirementId: string, observed: ConfigRetryObservation) {
  const latest = await interfaceConfigApi.continuation(requirementId, { candidateId: observed.candidateId, contentToken: observed.contentToken }).catch(() => null)
  if (latest?.snapshotId === observed.snapshotId && latest.attemptId !== observed.attemptId) return configExtractionTarget(latest)
}

function refreshConfigWorkflow(client: QueryClient, requirementId: string, command: Command) {
  return Promise.all([
    client.invalidateQueries({ queryKey: rootKey(requirementId) }),
    client.invalidateQueries({ queryKey: ['generationChain', requirementId] }),
    client.invalidateQueries({ queryKey: ['candidateWorkflow', requirementId, 'api'] }),
    command.kind === 'continueExtraction' && client.invalidateQueries({ queryKey: ['apiMatchExtraction', requirementId] }),
  ])
}

async function executeConfigCommand(requirementId: string, command: Command, replay: boolean): Promise<Receipt> {
  switch (command.kind) {
    case 'run': {
      const r = await interfaceConfigApi.run(requirementId, command.body)
      if (r.requestId !== command.body.requestId || typeof r.attemptId !== 'string' || !r.attemptId.trim()) {
        throw new Error('捕获请求回执缺少有效标识或与原请求不一致，请重试上次请求。')
      }
      return { kind: 'run', attemptId: r.attemptId }
    }
    case 'create': {
      const r = await interfaceConfigApi.create(requirementId, command.body)
      return { kind: 'create', candidateId: r.candidateId, candidateToken: r.candidateToken, currentAttemptId: r.currentAttemptId }
    }
    case 'edit': {
      const r = await interfaceConfigApi.edit(requirementId, command.id, command.body)
      return { kind: 'edit', candidateId: r.candidateId, candidateToken: r.candidateToken, currentAttemptId: r.currentAttemptId }
    }
    case 'derive': {
      const r = await interfaceConfigApi.derive(requirementId, command.id, command.body)
      return { kind: 'derive', candidateId: r.candidateId, candidateToken: r.candidateToken }
    }
    case 'adopt': {
      if (!replay) {
        const check = await interfaceConfigApi.checkAdoption(requirementId, command.body)
        if (!check.canAdopt) throw new ApiError('无法采用该候选，请复核选集。', 409, 409, { reason: check.blockingSources?.[0]?.reason })
      }
      return { kind: 'adopt', ...(await interfaceConfigApi.adopt(requirementId, command.body)) }
    }
    case 'continueExtraction': {
      const result = await interfaceConfigApi.continueExtraction(requirementId, command.body)
      const target = configExtractionTarget({ ...command.body.observed, attemptId: result.attemptId })
      if (!target) throw new Error('未收到本次提取的尝试标识。')
      return { kind: 'continueExtraction', target }
    }
  }
}

function useTrackedAttempt(requirementId: string, enabled: boolean, scope: 'own' | 'external', attemptId?: string) {
  return useQuery({
    queryKey: [...rootKey(requirementId), 'attempt', scope, attemptId],
    queryFn: () => interfaceConfigApi.attempt(requirementId, attemptId),
    enabled: enabled && Boolean(attemptId), retry: false,
    refetchInterval: q => !enabled || q.state.error ? false : !q.state.data?.attempt || refreshing(q.state.data.attempt) ? CANDIDATE_ACTIVE_POLL_INTERVAL : false,
  })
}

export function useInterfaceConfig(requirementId: string, actorId: string | undefined, enabled: boolean) {
  const client = useQueryClient()
  const paneActive = usePaneActive()
  const current = useInterfaceConfigCurrent(requirementId, enabled, true)
  const adoption = useAdoptionSync(requirementId, current)
  const [selection, setSelection] = useState<{ candidateId?: string; observedAttemptId?: string }>({})
  const [targetAttempt, setTargetAttempt] = useState<string>()
  const [externalAttemptId, setExternalAttemptId] = useState<string>()
  const [conflictLegacyRunId, setConflictLegacyRunId] = useState<string>()
  const [page, setPage] = useState(1)
  const [error, setError] = useState<{ message: string; command: Command }>()
  const pendingKey = [...rootKey(requirementId), 'command', actorId]
  const pending = useQuery<Pending | null>({ queryKey: pendingKey, queryFn: () => null, enabled: false, gcTime: Infinity }).data
  const candidates = useQuery({
    queryKey: [...rootKey(requirementId), 'candidates', page],
    queryFn: () => interfaceConfigApi.list(requirementId, page, pageSize),
    enabled: enabled && paneActive, retry: false,
  })
  const latest = useQuery({
    queryKey: [...rootKey(requirementId), 'attempt', 'latest'],
    queryFn: () => interfaceConfigApi.attempt(requirementId),
    enabled: enabled && paneActive, retry: false,
    refetchInterval: q => !paneActive || q.state.error ? false : refreshing(q.state.data?.attempt) ? CANDIDATE_ACTIVE_POLL_INTERVAL : CANDIDATE_IDLE_POLL_INTERVAL,
  })
  const exact = useTrackedAttempt(requirementId, enabled && paneActive, 'own', targetAttempt)
  const externalAttemptQuery = useTrackedAttempt(requirementId, enabled && paneActive, 'external', externalAttemptId)
  const ownAttempt = targetAttempt && exact.data?.attempt?.attemptId === targetAttempt ? exact.data.attempt : undefined
  const externalAttempt = externalAttemptId && externalAttemptQuery.data?.attempt?.attemptId === externalAttemptId ? externalAttemptQuery.data.attempt : undefined
  const matchedCandidate = ownAttempt?.status === 'succeeded' && ownAttempt.candidateId &&
    ownAttempt.attemptId !== selection.observedAttemptId ? ownAttempt.candidateId : undefined
  const candidateId = matchedCandidate ?? selection.candidateId
  const candidate = useConfigCandidate(requirementId, candidateId, enabled)
  const setCandidateId = (id?: string) => setSelection({ candidateId: id, observedAttemptId: targetAttempt })
  const latestAttempt = latest.data?.attempt
  const waitingForOwn = Boolean(targetAttempt && !exact.isError && (!ownAttempt || refreshing(ownAttempt)))
  const waitingForExternal = Boolean(externalAttemptId && !externalAttemptQuery.isError && (!externalAttempt || refreshing(externalAttempt)))
  const attempt = waitingForOwn ? ownAttempt : waitingForExternal ? externalAttempt : latestAttempt ?? ownAttempt
  const result = ownAttempt?.status === 'succeeded' ? ownAttempt : attempt
  const succeededKey = [ownAttempt, externalAttempt, latestAttempt].map(a => a?.status === 'succeeded' ? a.attemptId : '').join('|')
  useEffect(() => {
    if (!succeededKey.replace(/\|/g, '')) return
    void client.invalidateQueries({ queryKey: [...rootKey(requirementId), 'candidates'] })
    void client.invalidateQueries({ queryKey: ['generationChain', requirementId] })
  }, [client, requirementId, succeededKey])
  const ownStatus = ownAttempt?.status
  const externalStatus = externalAttempt?.status
  useEffect(() => {
    const ownDone = Boolean(ownStatus && !['queued', 'running'].includes(ownStatus))
    const externalDone = Boolean(externalStatus && !['queued', 'running'].includes(externalStatus))
    if (!ownDone && !externalDone) return
    void client.invalidateQueries({ queryKey: [...rootKey(requirementId), 'attempt', 'latest'] })
    void client.invalidateQueries({ queryKey: configCurrentKey(requirementId) })
    if (externalDone) { setExternalAttemptId(undefined); setError(prev => prev?.message === errorLabels.stage_active ? undefined : prev) }
  }, [client, externalAttemptId, externalStatus, ownStatus, requirementId, targetAttempt])

  async function perform(command: Command, replay = false): Promise<Receipt | undefined> {
    const saved = client.getQueryData<Pending | null>(pendingKey)
    if (saved && (!replay || !saved.uncertain || saved.command !== command)) return
    client.setQueryData<Pending>(pendingKey, { command, uncertain: false })
    const ownsCommand = () => client.getQueryData<Pending | null>(pendingKey)?.command.body.requestId === command.body.requestId
    setError(undefined)
    let uncertain = false
    try {
      const receipt = await executeConfigCommand(requirementId, command, replay)
      if (!ownsCommand()) return
      if (receipt.kind === 'run') { setExternalAttemptId(undefined); setTargetAttempt(receipt.attemptId) }
      else if (receipt.kind === 'create' || receipt.kind === 'edit' || receipt.kind === 'derive') setCandidateId(receipt.candidateId)
      else if (receipt.kind === 'adopt') {
        setCandidateId(undefined)
        await adoption.acknowledge(receipt, (command as Extract<Command, { kind: 'adopt' }>).body.expectedCurrentToken)
      }
      return receipt
    } catch (failure) {
      if (!ownsCommand()) return
      const data = configErrorData(failure)
      if (data?.reason === 'stage_active' && data.attemptId) setExternalAttemptId(data.attemptId)
      if (data?.reason === 'stage_active' && data.legacyMatchRunId) setConflictLegacyRunId(data.legacyMatchRunId)
      uncertain = !(failure instanceof ApiError) || failure.status >= 500 || failure.status === 408
      if (command.kind === 'continueExtraction' && (uncertain || data?.reason === 'continuation_changed' || data?.reason === 'concurrent_change')) {
        const target = await readReplacementExtraction(requirementId, command.body.observed)
        if (!ownsCommand()) return
        if (target) { uncertain = false; return { kind: command.kind, target } }
      }
      setError({ message: configErrorLabel(failure), command })
    } finally {
      if (ownsCommand()) {
        await refreshConfigWorkflow(client, requirementId, command)
        if (ownsCommand()) client.setQueryData<Pending | null>(pendingKey, uncertain ? { command, uncertain } : null)
      }
    }
  }

  const unifiedRunning = refreshing(attempt) || waitingForOwn || waitingForExternal
  const legacyMatchActive = Boolean(current.data?.active && !unifiedRunning && !externalAttemptId)
  const legacyMatchRunId = current.data?.legacyMatchRunId ?? (current.data?.active ? conflictLegacyRunId : undefined) ?? undefined
  return {
    current, adoption, candidate, candidates, candidateId, setCandidateId, page, setPage, pageSize, latest, exact, externalAttemptQuery, attempt, result,
    running: unifiedRunning, legacyMatchActive, legacyMatchRunId, pending, error,
    submit: (command: ConfigCommand) => perform({ ...command, body: { ...command.body, requestId: randomId() } } as Command),
    replay: () => pending?.uncertain ? perform(pending.command, true) : Promise.resolve(undefined),
  }
}
