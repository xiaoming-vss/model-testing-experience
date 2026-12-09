import { useEffect, useState, useSyncExternalStore } from 'react'
import { useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { CANDIDATE_ACTIVE_POLL_INTERVAL, CANDIDATE_IDLE_POLL_INTERVAL } from '@/domain/runs/polling'
import { ApiError } from '@/shared/api/request'
import { usePaneActive } from '@/shared/ui/paneActivity'
import { randomId } from '@/shared/utils/crypto'
import { getErrorMessage } from '@/utils/format'
import { configErrorData, configExtractionTarget, interfaceConfigApi, type ConfigContinuationIdentity, type ConfigExtractionTarget, type ConfigRetryObservation, type InterfaceConfigAttempt, type InterfaceConfigCandidate, type InterfaceConfigCurrent } from '../api/interfaceConfig.api'

const rootKey = (requirementId: string) => ['interfaceConfig', requirementId] as const
export const configCurrentKey = (requirementId: string) => [...rootKey(requirementId), 'current'] as const
const adoptionKey = (requirementId: string) => [...rootKey(requirementId), 'acknowledgedAdoption'] as const
export const configDetailKey = (requirementId: string, id: string) => [...rootKey(requirementId), 'candidate', id] as const
const pageSize = 20

export function readyConfigCandidate(client: QueryClient, requirementId: string, id: string) {
  const reading = client.getQueryState<InterfaceConfigCandidate>(configDetailKey(requirementId, id))
  if (reading?.status === 'success' && reading.fetchStatus === 'idle' && !reading.isInvalidated && reading.data?.candidateId === id) {
    return reading.data
  }
}

export function useConfigCandidateReady(requirementId: string, id?: string | null) {
  const client = useQueryClient()
  // With a zero stale time, the observer's isStale flag cannot distinguish invalidation.
  return useSyncExternalStore(client.getQueryCache().subscribe, () => !id || Boolean(readyConfigCandidate(client, requirementId, id)))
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
  | { kind: 'create' | 'edit' | 'derive'; candidateId: string }
  | ({ kind: 'adopt' } & Awaited<ReturnType<typeof interfaceConfigApi.adopt>>)

type WithoutRequestId<T> = T extends { requestId: string } ? Omit<T, 'requestId'> : never
export type ConfigCommand = Command extends infer C ? C extends Command
  ? Omit<C, 'body'> & { body: WithoutRequestId<C['body']> }
  : never : never

const errorLabels: Record<string, string> = {
  stage_active: '已有匹配在运行，等待本次运行完成即可。',
  concurrent_change: '配置已被更新。已刷新最新版本，请复核后重试。',
  continuation_changed: '本次提取状态已变化。已刷新提取记录，请复核后重试。',
  candidate_frozen: '该候选已冻结。补选时将保存为新候选。',
  request_reused: '请求已用于其他操作，请复核当前版本后重试。',
  source_stale: '配置依据已更新，请复核后重试。',
  source_conflict: '配置依据与当前操作不一致，请复核后重试。',
  missing_material: '请先采用材料整理结果。',
  empty_repository_scope: '需求暂无可用关联仓库，请维护仓库关联后重新生成新版本。',
  api_interface_match_disabled: '自动匹配暂未启用，无法在此新建配置；请管理员开启自动匹配后重新生成新版本。',
  api_interface_config_disabled: '接口配置修改暂未启用，可查看已采用的版本。',
  interface_unavailable: '选集包含不可用接口，请重新生成新版本或联系管理员维护接口定义。',
  invalid_dependency_graph: '关系图有无法保存的步骤、连线或字段，请查看具体问题。',
  dependency_definition_changed: '场景引用的接口定义已更新。请重新匹配并复核关系后再采用。',
  scenario_incomplete: '场景仍有依赖缺口，请核对采用版本。',
  empty_interface_selection: '请至少保留一个可用接口。',
  ambiguous_legacy_source: '存在多份历史接口配置，请返回 API 测试分组查看原有配置。',
}

export function configErrorLabel(error: unknown) {
  if (error instanceof ApiError && error.status === 403) return '当前账号无权执行此操作。'
  return errorLabels[configErrorData(error)?.reason ?? ''] ?? getErrorMessage(error)
}

export function useInterfaceConfigCurrent(requirementId: string, enabled = true) {
  const active = usePaneActive()
  return useQuery({
    queryKey: configCurrentKey(requirementId),
    queryFn: ({ signal }) => interfaceConfigApi.current(requirementId, signal),
    enabled: enabled && active && Boolean(requirementId),
    retry: false, refetchOnWindowFocus: true,
  })
}

type AcknowledgedAdoption = ConfigContinuationIdentity & { previousToken: string }

function matchesCurrent(source: ConfigContinuationIdentity, current?: InterfaceConfigCurrent) {
  return source.candidateId === current?.candidateId && source.contentToken === current.currentToken
}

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
  const expected = useQuery<AcknowledgedAdoption | null>({
    queryKey: key, queryFn: () => null, enabled: false, gcTime: Infinity,
  }).data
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
    // An explicit fresh read can follow a subsequent adoption by another client.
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

function refreshing(attempt?: InterfaceConfigAttempt | null) {
  return attempt?.status === 'queued' || attempt?.status === 'running'
}

export function useConfigCandidate(requirementId: string, candidateId: string | undefined, enabled: boolean) {
  const active = usePaneActive()
  return useQuery({
    queryKey: configDetailKey(requirementId, candidateId ?? ''),
    queryFn: () => interfaceConfigApi.detail(requirementId, candidateId!),
    enabled: enabled && active && Boolean(candidateId),
    retry: false,
  })
}

async function readReplacementExtraction(requirementId: string, observed: ConfigRetryObservation) {
  const { candidateId, contentToken } = observed
  const latest = await interfaceConfigApi.continuation(requirementId, { candidateId, contentToken }).catch(() => null)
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

export function useInterfaceConfig(requirementId: string, actorId: string | undefined, enabled: boolean) {
  const client = useQueryClient()
  const paneActive = usePaneActive()
  const current = useInterfaceConfigCurrent(requirementId, enabled)
  const adoption = useAdoptionSync(requirementId, current)
  const [selection, setSelection] = useState<{ candidateId?: string; observedAttemptId?: string }>({})
  const [targetAttempt, setTargetAttempt] = useState<string>()
  const [page, setPage] = useState(1)
  const [error, setError] = useState<{ message: string; command: Command; validation?: NonNullable<ReturnType<typeof configErrorData>>['validation'] }>()
  const pendingKey = [...rootKey(requirementId), 'command', actorId]
  const pending = useQuery<Pending | null>({
    queryKey: pendingKey, queryFn: () => null, enabled: false, gcTime: Infinity,
  }).data
  const candidates = useQuery({
    queryKey: [...rootKey(requirementId), 'candidates', page],
    queryFn: () => interfaceConfigApi.list(requirementId, page, pageSize),
    enabled: enabled && paneActive, retry: false,
  })
  const latest = useQuery({
    queryKey: [...rootKey(requirementId), 'attempt', 'latest'],
    queryFn: () => interfaceConfigApi.attempt(requirementId),
    enabled: enabled && paneActive,
    retry: false,
    refetchInterval: query => !paneActive || query.state.error ? false
      : refreshing(query.state.data?.attempt) ? CANDIDATE_ACTIVE_POLL_INTERVAL : CANDIDATE_IDLE_POLL_INTERVAL,
  })
  const exact = useQuery({
    queryKey: [...rootKey(requirementId), 'attempt', targetAttempt],
    queryFn: () => interfaceConfigApi.attempt(requirementId, targetAttempt),
    enabled: enabled && paneActive && Boolean(targetAttempt), retry: false,
    refetchInterval: query => !paneActive || query.state.error ? false
      : !query.state.data?.attempt || refreshing(query.state.data.attempt) ? CANDIDATE_ACTIVE_POLL_INTERVAL : false,
  })
  const ownAttempt = exact.data?.attempt
  const matchedGraph = current.data?.capabilities?.dependencyGraphEnabled && ownAttempt?.status === 'succeeded' &&
    ownAttempt.attemptId !== selection.observedAttemptId ? ownAttempt.candidateId : undefined
  const candidateId = matchedGraph ?? selection.candidateId
  const candidate = useConfigCandidate(requirementId, candidateId, enabled)
  function setCandidateId(id?: string) {
    setSelection({ candidateId: id, observedAttemptId: targetAttempt })
  }
  const latestAttempt = latest.data?.attempt
  const waitingForOwn = Boolean(targetAttempt && !exact.isError && (!ownAttempt || refreshing(ownAttempt)))
  const attempt = waitingForOwn ? ownAttempt : latestAttempt ?? ownAttempt
  const result = ownAttempt?.status === 'succeeded' ? ownAttempt : attempt
  const ownSucceededId = ownAttempt?.status === 'succeeded' ? ownAttempt.attemptId : undefined
  const latestSucceededId = latestAttempt?.status === 'succeeded' ? latestAttempt.attemptId : undefined
  useEffect(() => {
    if (!ownSucceededId && !latestSucceededId) return
    void client.invalidateQueries({ queryKey: [...rootKey(requirementId), 'candidates'] })
    void client.invalidateQueries({ queryKey: ['generationChain', requirementId] })
  }, [client, latestSucceededId, ownSucceededId, requirementId])
  const ownStatus = ownAttempt?.status
  useEffect(() => {
    if (ownStatus && !['queued', 'running'].includes(ownStatus)) {
      void client.invalidateQueries({ queryKey: [...rootKey(requirementId), 'attempt', 'latest'] })
    }
  }, [client, ownStatus, requirementId, targetAttempt])

  async function perform(command: Command, replay = false): Promise<Receipt | undefined> {
    const saved = client.getQueryData<Pending | null>(pendingKey)
    if (saved && (!replay || !saved.uncertain || saved.command !== command)) return
    client.setQueryData<Pending>(pendingKey, { command, uncertain: false })
    const ownsCommand = () => client.getQueryData<Pending | null>(pendingKey)?.command.body.requestId === command.body.requestId
    setError(undefined)
    let uncertain = false
    try {
      let receipt: Receipt
      switch (command.kind) {
        case 'run': {
          const result = await interfaceConfigApi.run(requirementId, command.body)
          if (ownsCommand()) setTargetAttempt(result.attemptId)
          receipt = { kind: command.kind, attemptId: result.attemptId }
          break
        }
        case 'create':
        case 'edit': {
          const result = command.kind === 'create'
            ? await interfaceConfigApi.create(requirementId, command.body)
            : await interfaceConfigApi.edit(requirementId, command.id, command.body)
          // A replay returns the original receipt, which may describe an older version.
          if (ownsCommand()) setCandidateId(result.candidateId)
          receipt = { kind: command.kind, candidateId: result.candidateId }
          break
        }
        case 'derive': {
          const result = await interfaceConfigApi.derive(requirementId, command.id, command.body)
          if (ownsCommand()) setCandidateId(result.candidateId)
          receipt = { kind: command.kind, candidateId: result.candidateId }
          break
        }
        case 'adopt': {
          if (!replay) {
            const check = await interfaceConfigApi.checkAdoption(requirementId, command.body)
            if (!check.canAdopt) {
              const reason = check.blockingSources?.[0]?.reason
              throw new ApiError('无法采用该候选，请复核选集。', 409, 409, { reason })
            }
          }
          // On replay, server adoption deduplicates by requestId before checking stale tokens.
          const result = await interfaceConfigApi.adopt(requirementId, command.body)
          if (ownsCommand()) {
            setCandidateId(undefined)
            await adoption.acknowledge(result, command.body.expectedCurrentToken)
          }
          receipt = { kind: command.kind, ...result }
          break
        }
        case 'continueExtraction': {
          const result = await interfaceConfigApi.continueExtraction(requirementId, command.body)
          const target = configExtractionTarget({ ...command.body.observed, attemptId: result.attemptId })
          if (!target) throw new Error('未收到本次提取的尝试标识。')
          receipt = { kind: command.kind, target }
          break
        }
      }
      if (!ownsCommand()) return
      return receipt
    } catch (failure) {
      if (!ownsCommand()) return
      const data = configErrorData(failure)
      if (data?.reason === 'stage_active' && data.attemptId) setTargetAttempt(data.attemptId)
      uncertain = !(failure instanceof ApiError) || failure.status >= 500 || failure.status === 408
      if (command.kind === 'continueExtraction' && (uncertain || data?.reason === 'continuation_changed' || data?.reason === 'concurrent_change')) {
        const target = await readReplacementExtraction(requirementId, command.body.observed)
        if (!ownsCommand()) return
        if (target) {
          uncertain = false
          return { kind: command.kind, target }
        }
      }
      setError({ message: configErrorLabel(failure), command, validation: data?.validation })
    } finally {
      if (ownsCommand()) {
        await refreshConfigWorkflow(client, requirementId, command)
        if (ownsCommand()) client.setQueryData<Pending | null>(pendingKey, uncertain ? { command, uncertain } : null)
      }
    }
  }

  function submit(command: ConfigCommand) {
    return perform({ ...command, body: { ...command.body, requestId: randomId() } } as Command)
  }

  return {
    current, adoption, candidate, candidates, candidateId, setCandidateId, page, setPage, pageSize, latest, exact, attempt, result,
    running: refreshing(attempt) || waitingForOwn, pending, error, submit,
    replay: () => pending?.uncertain ? perform(pending.command, true) : Promise.resolve(undefined),
  }
}
