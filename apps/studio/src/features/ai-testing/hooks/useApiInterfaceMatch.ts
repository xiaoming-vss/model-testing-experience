import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { ApiError } from '@/shared/api/request'
import { usePaneActive } from '@/shared/ui/paneActivity'
import { randomId } from '@/shared/utils/crypto'
import { getErrorMessage } from '@/utils/format'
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

export function useApiInterfaceMatch(requirementId: string, open: boolean) {
  const paneActive = usePaneActive()
  const client = useQueryClient()
  const key = ['apiInterfaceMatch', requirementId, 'latest']
  const [disabledCapabilities, setDisabledCapabilities] = useState<string[]>([])
  const [refreshRunId, setRefreshRunId] = useState<string>()
  const read = useQuery({
    queryKey: key,
    queryFn: ({ signal }) => apiInterfaceMatch.latest(requirementId, signal),
    enabled: open && paneActive,
    retry: false,
    refetchInterval: query => {
      const status = query.state.data?.run?.status
      return open && paneActive && !query.state.error && (status === 'queued' || status === 'running') ? 2_000 : false
    },
  })
  const run = read.data?.run
  const command = useRef<(() => Promise<string | undefined>) | null>(null)
  const lock = useRef(false)
  const mutation = useMutation({
    mutationFn: async (write: () => Promise<string | undefined>) => {
      await client.cancelQueries({ queryKey: key })
      try {
        const attemptId = await write()
        command.current = null
        return attemptId
      } catch (error) {
        const { reason, capability } = matchErrorData(error) ?? {}
        // A transport failure leaves the outcome unknown. Reuse the exact command.
        if (error instanceof ApiError && error.status < 500) command.current = null
        if (reason === 'api_interface_match_disabled' && capability) {
          setDisabledCapabilities(previous => [...previous, capability])
        }
        if (run && reason && catalogConflicts.has(reason)) setRefreshRunId(run.runId)
        throw error
      } finally {
        await client.cancelQueries({ queryKey: key })
        await client.invalidateQueries({ queryKey: key })
        lock.current = false
      }
    },
  })
  function submit(write: (requestId: string) => Promise<string | undefined>) {
    if (lock.current) return
    lock.current = true
    const requestId = randomId()
    const replay = () => write(requestId)
    command.current = replay
    mutation.mutate(replay)
  }
  const update = (change: MatchDraftChange) => {
    if (!run?.candidateId) return
    submit(async requestId => {
      await apiInterfaceMatch.update(requirementId, run.runId, {
        ...change, requestId, expectedDraftRevision: run.draftRevision,
      })
      return undefined
    })
  }
  const start = (connectionId: string, reason?: 'refresh_sources' | 'match_failed') => submit(async requestId => {
    const body = { requestId, connectionId }
    if (run && reason) await apiInterfaceMatch.retry(requirementId, run.runId, { ...body, reason })
    else await apiInterfaceMatch.start(requirementId, body)
    return undefined
  })
  const confirm = (connectionId: string, scope: MatchConfirmScope) => {
    if (!run?.candidateId) return
    submit(async requestId => (await apiInterfaceMatch.confirm(requirementId, run.runId, {
      ...scope, requestId, connectionId, candidateId: run.candidateId, expectedDraftRevision: run.draftRevision,
    })).extractionAttemptId)
  }
  const retryExtraction = (connectionId: string, failedAttemptId: string) => {
    const confirmationId = run?.confirmation?.confirmationId
    if (!confirmationId) return
    submit(async requestId => (await apiInterfaceMatch.retryExtraction(requirementId, confirmationId, {
      requestId, connectionId, failedAttemptId,
    })).extractionAttemptId)
  }
  return {
    read, run, start, update, confirm, retryExtraction, mutation,
    refreshRequired: Boolean(run && refreshRunId === run.runId),
    matchDisabled: disabledCapabilities.includes('api_interface_match/1.0'),
    generationDisabled: disabledCapabilities.some(item => item === 'api_interface_match/1.0' || item === 'api_match_context/1.0'),
    canReplay: Boolean(mutation.error && (!(mutation.error instanceof ApiError) || mutation.error.status >= 500)),
    retryCommand: () => {
      if (!command.current || lock.current) return
      lock.current = true
      mutation.mutate(command.current)
    },
  }
}
