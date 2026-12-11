import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { CANDIDATE_ACTIVE_POLL_INTERVAL } from '@/domain/runs/polling'
import { ApiError } from '@/shared/api/request'
import { usePaneActive } from '@/shared/ui/paneActivity'
import { randomId } from '@/shared/utils/crypto'
import { getErrorMessage } from '@/utils/format'
import { apiInterfaceMatch, matchErrorData, type ExtractionTarget } from '../api/apiInterfaceMatch.api'

const reasons: Record<string, string> = {
  api_interface_match_disabled: '历史确认的提取恢复暂未启用。如需继续，请在统一接口配置中复制该来源为新候选。',
  repo_query_failed: '所有有效软件仓库的接口查询均失败。',
  match_failed: '历史接口匹配未完成。',
  source_stale: '原确认来源已发生漂移，无法按原范围重试提取；请从统一接口配置复制为新候选。',
  source_conflict: '原确认来源与当前要求不一致，无法按原范围重试提取。',
  direct_reference_changed: '目录中的直接引用已变化。',
  interface_version_changed: '接口定义版本已变化。',
  interface_unavailable: '接口定义已不可用。',
  request_id_conflict: '此请求标识已用于其他操作，请刷新后重新提交。',
  extraction_not_failed: '当前提取记录不处于可重试的失败状态，请查看配置提取。',
  extraction_superseded: '该确认已有更新的提取尝试，请查看最新配置提取。',
}

export function legacyMatchErrorLabel(reason?: string) {
  return reason ? reasons[reason] : undefined
}

export function describeLegacyMatchError(error: unknown) {
  if (error instanceof ApiError && error.status === 403) return '当前账号无权执行此操作。'
  return legacyMatchErrorLabel(matchErrorData(error)?.reason) ?? getErrorMessage(error)
}

function isFinalMatchError(error: unknown) {
  return error instanceof ApiError && [400, 401, 403, 404, 405, 409, 410, 412, 422].includes(error.status)
}

type RetryExtractionCommand = {
  runId: string
  candidateId: string
  confirmationId: string
  firstAttemptId: string
  body: { connectionId: string; failedAttemptId: string }
}

type PendingCommand = { command: RetryExtractionCommand; requestId: string; state: 'sending' | 'unknown' }

export function useLegacyMatchHistory(
  requirementId: string,
  actorId: string | undefined,
  open: boolean,
  runId?: string,
) {
  const paneActive = usePaneActive()
  const client = useQueryClient()
  const key = ['legacyMatchHistory', actorId, requirementId, runId ?? 'latest'] as const
  const pendingKey = ['legacyMatchHistory', actorId, requirementId, runId ?? 'latest', 'pending'] as const
  const pending = useQuery<PendingCommand | null>({
    queryKey: pendingKey,
    queryFn: () => null,
    enabled: false,
    gcTime: Infinity,
  }).data
  const [generationDisabled, setGenerationDisabled] = useState(false)
  const [commandError, setCommandError] = useState<Error>()

  const read = useQuery({
    queryKey: key,
    queryFn: ({ signal }) => runId
      ? apiInterfaceMatch.read(requirementId, runId, signal)
      : apiInterfaceMatch.latest(requirementId, signal),
    enabled: open && paneActive && Boolean(requirementId),
    retry: false,
    refetchInterval: query => {
      const status = query.state.data?.run?.status
      return open && paneActive && !query.state.error && (status === 'queued' || status === 'running')
        ? CANDIDATE_ACTIVE_POLL_INTERVAL
        : false
    },
  })

  const run = read.data?.run
  const mutation = useMutation({
    mutationFn: async ({ command, requestId }: { command: RetryExtractionCommand; requestId: string }): Promise<ExtractionTarget | undefined> => {
      const ownsCommand = () => client.getQueryData<PendingCommand>(pendingKey)?.requestId === requestId
      let sent = false
      try {
        await client.cancelQueries({ queryKey: key })
        if (!ownsCommand()) return
        sent = true
        const receipt = await apiInterfaceMatch.retryExtraction(
          requirementId,
          command.confirmationId,
          { ...command.body, requestId },
          { runId: command.runId, candidateId: command.candidateId, firstAttemptId: command.firstAttemptId },
        )
        if (ownsCommand()) {
          return { attemptId: receipt.extractionAttemptId, confirmationId: receipt.confirmationId }
        }
      } catch (error) {
        const { reason, capability } = matchErrorData(error) ?? {}
        if (reason === 'api_interface_match_disabled' && (!capability || capability === 'api_match_context/1.0' || capability === 'api_interface_match/1.0')) {
          setGenerationDisabled(true)
        }
        if (ownsCommand() && sent && !isFinalMatchError(error)) {
          client.setQueryData<PendingCommand>(pendingKey, { command, requestId, state: 'unknown' })
        }
        throw error
      } finally {
        if (ownsCommand()) {
          await client.cancelQueries({ queryKey: key })
          await client.invalidateQueries({ queryKey: key })
          await client.invalidateQueries({ queryKey: ['generationChain', requirementId] })
          if (ownsCommand() && client.getQueryData<PendingCommand>(pendingKey)?.state === 'sending') {
            client.setQueryData(pendingKey, null)
          }
        }
      }
    },
  })

  const ready = Boolean(actorId && read.isSuccess && !read.isFetching && read.data)

  function retryExtraction(connectionId: string, failedAttemptId: string) {
    if (!run?.candidateId || !run.confirmation) return
    if (client.getQueryData(pendingKey)) return
    const latest = client.getQueryState(key)
    if (!ready || latest?.status !== 'success' || latest.fetchStatus !== 'idle' || latest.data !== read.data) {
      setCommandError(new Error('历史匹配记录正在刷新，请确认状态后再重试提取。'))
      return
    }
    setCommandError(undefined)
    const command: RetryExtractionCommand = {
      runId: run.runId,
      candidateId: run.candidateId,
      confirmationId: run.confirmation.confirmationId,
      firstAttemptId: run.confirmation.extractionAttemptId,
      body: { connectionId, failedAttemptId },
    }
    const requestId = randomId()
    client.setQueryData<PendingCommand>(pendingKey, { command, requestId, state: 'sending' })
    mutation.mutate({ command, requestId })
  }

  function retryCommand() {
    const saved = client.getQueryData<PendingCommand>(pendingKey)
    if (!actorId || saved?.state !== 'unknown' || read.isFetching) return
    setCommandError(undefined)
    client.setQueryData(pendingKey, { ...saved, state: 'sending' })
    mutation.mutate({ command: saved.command, requestId: saved.requestId })
  }

  return {
    read,
    run,
    mutation,
    ready,
    pending,
    commandError,
    generationDisabled,
    retryExtraction,
    retryCommand,
  }
}
