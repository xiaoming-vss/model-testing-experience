import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { ApiError } from '@/shared/api/request'
import { usePaneActive } from '@/shared/ui/paneActivity'
import { randomId } from '@/shared/utils/crypto'
import { getErrorMessage } from '@/utils/format'
import { isFinalMatchError, runMatchCommand, type MatchCommand } from '../api/apiMatchCommands'
import { apiInterfaceMatch, matchErrorData, type MatchConfirmScope, type MatchDraftChange } from '../api/apiInterfaceMatch.api'

const reasons: Record<string, string> = {
  api_interface_match_disabled: '此阶段暂未启用。可使用手动选择接口。',
  missing_material: '请先采用材料整理结果。',
  missing_profile: '请先采用仓库画像。',
  profile_material_changed: '材料整理已更新，请重新生成并采用仓库画像。',
  empty_repository_scope: '没有符合画像和需求关联的软件仓库绑定。请检查仓库关联或手动选择接口。',
  material_limit_reached: '材料超出匹配上限。请缩小材料范围或手动选择接口。',
  repo_query_failed: '所有有效软件仓库的接口查询均失败。',
  match_failed: '接口匹配失败，请重试。',
  stage_active: '阶段已有运行，请等待该运行结束。',
  source_stale: '匹配来源已变更，请刷新匹配。',
  source_conflict: '匹配来源已变更，请刷新匹配。',
  direct_reference_changed: '目录中的直接引用已变化，请刷新匹配。',
  interface_version_changed: '接口定义版本已变化，请复核最新定义。',
  interface_unavailable: '接口已不可用，请重新选择。',
  unsupported_definition: '此接口定义暂不支持生成，请更换接口。',
  draft_revision_conflict: '草稿已被更新。已选接口以刷新后的草稿为准，请复核后提交。',
  editable_run_exists: '其他成员或标签页已创建匹配，请查看最新运行。',
  draft_unavailable: '此草稿已确认或已替换，请查看最新运行。',
  superseded: '有更新的匹配运行，请查看最新运行。',
  candidate_changed: '匹配候选已更新，请复核最新候选。',
  request_id_conflict: '此请求标识已用于其他操作。请复核最新运行后重新提交。',
  extraction_not_failed: '当前失败记录与此次匹配确认不对应，请查看配置提取。',
  extraction_superseded: '配置提取已有更新的尝试，请查看配置提取。',
  invalid_repository_review: '仓库检索范围已更新，请重新复核场景。',
  invalid_scenario_scope: '可生成范围已变化，请重新核对场景。',
  incomplete_dependency_scope: '所选场景缺少依赖，请补齐依赖场景。',
  action_alignment_changed: '刷新后无法对齐此动作，请重新检查选择。',
}

export function matchErrorLabel(reason?: string) {
  return reason ? reasons[reason] : undefined
}

export function describeMatchError(error: unknown) {
  if (error instanceof ApiError && error.status === 403) return '当前账号无权执行此操作。'
  return matchErrorLabel(matchErrorData(error)?.reason) ?? getErrorMessage(error)
}

const catalogConflicts = new Set(['source_stale', 'source_conflict', 'direct_reference_changed'])

type PendingCommand = { command: MatchCommand; requestId: string; state: 'sending' | 'unknown' }

export function useApiInterfaceMatch(requirementId: string, actorId: string | undefined, open: boolean, recoveryRunId?: string) {
  const paneActive = usePaneActive()
  const client = useQueryClient()
  const key = ['apiInterfaceMatch', actorId, requirementId, recoveryRunId ?? 'latest']
  const pendingKey = ['apiInterfaceMatch', actorId, requirementId, 'pending']
  // The app query cache survives modal unmounts and is cleared by the auth provider.
  const storedPending = useQuery<PendingCommand | null>({
    queryKey: pendingKey, queryFn: () => null, enabled: false, gcTime: Infinity,
  }).data
  const pending = !recoveryRunId || (storedPending && 'runId' in storedPending.command && storedPending.command.runId === recoveryRunId)
    ? storedPending : undefined
  const [disabledCapabilities, setDisabledCapabilities] = useState<string[]>([])
  const [refreshRunId, setRefreshRunId] = useState<string>()
  const [commandError, setCommandError] = useState<Error>()
  const read = useQuery({
    queryKey: key,
    queryFn: ({ signal }) => recoveryRunId ? apiInterfaceMatch.read(requirementId, recoveryRunId, signal) : apiInterfaceMatch.latest(requirementId, signal),
    enabled: open && paneActive,
    retry: false,
    refetchInterval: query => {
      const status = query.state.data?.run?.status
      return open && paneActive && !query.state.error && (status === 'queued' || status === 'running') ? 2_000 : false
    },
  })
  const run = read.data?.run
  const mutation = useMutation({
    mutationFn: async ({ command, requestId, replay }: { command: MatchCommand; requestId: string; replay: boolean }) => {
      const ownsCommand = () => client.getQueryData<PendingCommand>(pendingKey)?.requestId === requestId
      let sent = replay
      try {
        await client.cancelQueries({ queryKey: key })
        if (command.kind === 'start' && !replay) {
          const latest = await apiInterfaceMatch.latest(requirementId)
          if (!ownsCommand()) return
          client.setQueryData(key, latest)
          if (latest.run !== null) throw new Error(reasons.editable_run_exists)
        }
        if (!ownsCommand()) return
        sent = true
        const target = await runMatchCommand(requirementId, command, requestId)
        if (ownsCommand()) return target
      } catch (error) {
        const { reason, capability, runId } = matchErrorData(error) ?? {}
        if (reason === 'api_interface_match_disabled' && capability) {
          setDisabledCapabilities(previous => [...previous, capability])
        }
        if (!recoveryRunId && reason === 'editable_run_exists' && typeof runId === 'string' && runId && ownsCommand()) {
          const latest = await apiInterfaceMatch.read(requirementId, runId).catch(() => undefined)
          if (latest && ownsCommand()) client.setQueryData(key, latest)
        }
        if (run && reason && catalogConflicts.has(reason)) setRefreshRunId(run.runId)
        if (ownsCommand() && sent && !isFinalMatchError(error)) {
          client.setQueryData<PendingCommand>(pendingKey, { command, requestId, state: 'unknown' })
        }
        throw error
      } finally {
        if (ownsCommand()) {
          await client.cancelQueries({ queryKey: key })
          await client.invalidateQueries({ queryKey: key })
          if (ownsCommand() && client.getQueryData<PendingCommand>(pendingKey)?.state === 'sending') {
            client.setQueryData(pendingKey, null)
          }
        }
      }
    },
  })
  const ready = Boolean(actorId && read.isSuccess && !read.isFetching && read.data)
  function submit(command: MatchCommand) {
    if (client.getQueryData(pendingKey)) return
    const latest = client.getQueryState(key)
    if (!ready || latest?.status !== 'success' || latest.fetchStatus !== 'idle' || latest.data !== read.data) {
      setCommandError(new Error('匹配运行正在更新或草稿已变化，请复核后重新提交。'))
      return
    }
    setCommandError(undefined)
    const requestId = randomId()
    client.setQueryData<PendingCommand>(pendingKey, { command, requestId, state: 'sending' })
    mutation.mutate({ command, requestId, replay: false })
  }
  return {
    read, run, mutation, ready, pending, commandError,
    start: (connectionId: string, reason?: 'refresh_sources' | 'match_failed') => {
      if (recoveryRunId) return
      if (run && reason) submit({ kind: 'retry', runId: run.runId, body: { connectionId, reason } })
      else if (run === null) submit({ kind: 'start', body: { connectionId } })
    },
    update: (change: MatchDraftChange) => {
      if (run?.candidateId) submit({ kind: 'update', runId: run.runId, body: { ...change, expectedDraftRevision: run.draftRevision } })
    },
    confirm: (connectionId: string, scope: MatchConfirmScope) => {
      if (run?.candidateId) submit({ kind: 'confirm', runId: run.runId,
        body: { ...scope, connectionId, candidateId: run.candidateId, expectedDraftRevision: run.draftRevision } })
    },
    retryExtraction: (connectionId: string, failedAttemptId: string) => {
      if (run?.candidateId && run.confirmation) submit({ kind: 'retryExtraction', runId: run.runId,
        candidateId: run.candidateId, confirmationId: run.confirmation.confirmationId,
        firstAttemptId: run.confirmation.extractionAttemptId, body: { connectionId, failedAttemptId } })
    },
    refreshRequired: Boolean(run && refreshRunId === run.runId),
    matchDisabled: disabledCapabilities.includes('api_interface_match/1.0'),
    generationDisabled: disabledCapabilities.some(item => item === 'api_interface_match/1.0' || item === 'api_match_context/1.0'),
    retryCommand: () => {
      const saved = client.getQueryData<PendingCommand>(pendingKey)
      if (!actorId || saved?.state !== 'unknown' || read.isFetching) return
      if (recoveryRunId && (!('runId' in saved.command) || saved.command.runId !== recoveryRunId)) return
      client.setQueryData(pendingKey, { ...saved, state: 'sending' })
      mutation.mutate({ command: saved.command, requestId: saved.requestId, replay: true })
    },
  }
}
