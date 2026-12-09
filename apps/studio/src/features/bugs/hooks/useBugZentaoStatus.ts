import { useCallback, useEffect, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { message } from '@/shared/utils/feedback'
import { randomId } from '@/shared/utils/crypto'
import { getAuthenticatedUserId } from '@/features/auth/api/auth.api'
import { bugsApi } from '../api/bugs.api'
import { getErrorMessage } from '@/utils/format'
import type { BugZentaoJob, BugZentaoPush, BugZentaoPushPayload, BugZentaoUpdatePayload } from '../types'
import { isZentaoJobActive, zentaoJobLabel, zentaoPollingInterval } from '../utils/zentaoJobs'
import {
  DEFAULT_FOLLOW_UP_RETRY_MESSAGE,
  readFollowUp,
  saveFollowUp,
  type ZentaoFollowUp,
} from '../utils/zentaoFollowUp'

type FailedFollowUp = {
  actor: string | null
  jobId: string
  requestId: string
  errorMessage: string
}

function isMatchingFieldsSuccess(job: BugZentaoJob | null | undefined, jobId: string) {
  return Boolean(job && job.jobId === jobId && job.taskType === 'zentao_bug_fields_update' && job.jobStatus === 'succeeded')
}

function hasIncompleteContent(data?: BugZentaoPush | null) {
  if (!data) return false
  const incomplete = (status?: string) => Boolean(status && !['none', 'succeeded'].includes(status))
  return incomplete(data.attachmentStatus) || incomplete(data.descriptionStatus)
}

function isContentConfirmedSynced(data?: BugZentaoPush | null, job?: BugZentaoJob | null) {
  if (!data || data.status !== 'succeeded' || hasIncompleteContent(data)) return false
  if (job?.taskType === 'zentao_bug_sync' && job.jobStatus === 'succeeded') return true
  return data.attachmentStatus === 'succeeded' || data.descriptionStatus === 'succeeded'
}

function classifyFollowUpState(
  data: BugZentaoPush,
  job: BugZentaoJob | null | undefined,
  next: ZentaoFollowUp,
  actor: string | null,
) {
  if (next.actor !== actor) return 'drop-local' as const
  // 仅在内容确实已同步完成时自动结算；无关同步的进行中/失败/取消不清理原续同步记录。
  if (isContentConfirmedSynced(data, job)) return 'clear' as const
  if (next.fieldsSucceeded) return 'restore-retry' as const
  if (!job) return 'keep' as const
  if (next.jobId === job.jobId) {
    if (isZentaoJobActive(job)) return 'keep' as const
    if (job.jobStatus !== 'succeeded') return 'clear' as const
    return next.started ? ('keep' as const) : ('submit' as const)
  }
  return 'clear' as const
}

function restoreFailedFollowUp(previous: FailedFollowUp | null, next: ZentaoFollowUp): FailedFollowUp {
  if (previous && previous.actor === next.actor && previous.requestId === next.requestId) return previous
  return {
    actor: next.actor,
    jobId: next.jobId,
    requestId: next.requestId,
    errorMessage: next.errorMessage ?? DEFAULT_FOLLOW_UP_RETRY_MESSAGE,
  }
}

function notifyJobFinished(job: BugZentaoJob) {
  if (job.jobStatus === 'succeeded') message.success(zentaoJobLabel(job))
  else if (job.jobStatus === 'failed') message.error(zentaoJobLabel(job))
  else message.warning(zentaoJobLabel(job))
}

export function useBugZentaoStatus(bugId: string) {
  const client = useQueryClient()
  const queryKey = ['bugZentaoPush', bugId]
  const request = useRef<{ input: string; id: string } | null>(null)
  const seen = useRef(new Map<string, BugZentaoJob['jobStatus']>())
  const followUp = useRef<ZentaoFollowUp | null>(null)
  const activeBugId = useRef(bugId)
  const followUpPendingRef = useRef(false)
  const [followUpPending, setFollowUpPending] = useState(false)
  const [failedFollowUp, setFailedFollowUp] = useState<FailedFollowUp | null>(null)
  const query = useQuery({
    queryKey, queryFn: () => bugsApi.getBugZentaoPush(bugId),
    refetchInterval: (q) => zentaoPollingInterval(q.state.data),
  })
  const data = query.data
  const job = data?.activeJob ?? data?.latestJob
  const accepted = useCallback((result: BugZentaoJob, syncAfterFields = false) => {
    seen.current.set(result.jobId, result.jobStatus)
    const actor = getAuthenticatedUserId()
    followUp.current = syncAfterFields
      ? { actor, jobId: result.jobId, requestId: randomId(), started: false } : null
    saveFollowUp(actor, bugId, followUp.current)
    followUpPendingRef.current = false
    setFollowUpPending(false)
    setFailedFollowUp(null)
    client.setQueryData<BugZentaoPush>(['bugZentaoPush', bugId], (current) => current && ({
      ...current, ready: false, activeJob: result, latestJob: result,
    }))
    message.info(syncAfterFields
      ? '已提交版本和指派人修改，完成后将继续同步附件和正文图片'
      : '已提交，执行结果将自动更新')
    void client.invalidateQueries({ queryKey: ['bugZentaoPush', bugId] })
  }, [bugId, client])

  const submitFollowUp = useCallback(async (target: ZentaoFollowUp) => {
    const actor = getAuthenticatedUserId()
    if (target.actor !== actor) return null
    const nextTarget: ZentaoFollowUp = {
      ...target, started: true, fieldsSucceeded: true, errorMessage: undefined,
    }
    followUp.current = nextTarget
    saveFollowUp(actor, bugId, nextTarget)
    request.current = { input: JSON.stringify({ bugId, type: 'sync', body: {} }), id: target.requestId }
    followUpPendingRef.current = true
    setFollowUpPending(true)
    setFailedFollowUp(null)
    try {
      const result = await bugsApi.submitBugZentaoSync(bugId, { requestId: target.requestId })
      if (activeBugId.current !== bugId) return result
      request.current = null
      accepted(result)
      return result
    } catch (error: unknown) {
      const errorMessage = getErrorMessage(error)
      const persistedFailure: ZentaoFollowUp = { ...nextTarget, errorMessage }
      saveFollowUp(actor, bugId, persistedFailure)
      if (activeBugId.current !== bugId) return null
      followUp.current = persistedFailure
      followUpPendingRef.current = false
      setFollowUpPending(false)
      setFailedFollowUp(restoreFailedFollowUp(null, persistedFailure))
      message.error(errorMessage)
      void client.invalidateQueries({ queryKey: ['bugZentaoPush', bugId] })
      return null
    }
  }, [accepted, bugId, client])

  useEffect(() => {
    activeBugId.current = bugId
    return () => {
      followUp.current = null
      followUpPendingRef.current = false
      setFollowUpPending(false)
      setFailedFollowUp(null)
    }
  }, [bugId])

  // 提示去重与活动刷新独立于续同步，避免续同步失败后因状态未变而永久跳过。
  useEffect(() => {
    if (!job) return
    const previous = seen.current.get(job.jobId)
    seen.current.set(job.jobId, job.jobStatus)
    if (previous === job.jobStatus || isZentaoJobActive(job)) return
    void client.invalidateQueries({ queryKey: ['bugActivities', bugId] })
    if (previous) notifyJobFinished(job) // Opening an old result refreshes history without another toast.
  }, [bugId, client, job])

  const clearFollowUp = useCallback((actor: string | null) => {
    saveFollowUp(actor, bugId, null)
    followUp.current = null
    setFailedFollowUp(null)
  }, [bugId])

  useEffect(() => {
    if (!data) return
    const actor = getAuthenticatedUserId()
    const next = followUp.current ?? readFollowUp(actor, bugId)
    if (!next) {
      setFailedFollowUp(null)
      return
    }
    const action = classifyFollowUpState(data, job, next, actor)
    if (action === 'drop-local') {
      followUp.current = null
      setFailedFollowUp(null)
    } else if (action === 'clear') {
      clearFollowUp(actor)
    } else if (action === 'submit') {
      void submitFollowUp({ ...next, fieldsSucceeded: true })
    } else if (action === 'restore-retry') {
      followUp.current = next
      if (!followUpPendingRef.current) {
        setFailedFollowUp(previous => restoreFailedFollowUp(previous, next))
      }
    }
  }, [bugId, clearFollowUp, data, job, submitFollowUp])

  const retryFollowUp = useCallback(async () => {
    if (followUpPending || isZentaoJobActive(job)) return null
    const actor = getAuthenticatedUserId()
    const next = followUp.current ?? readFollowUp(actor, bugId)
    if (!next || next.actor !== actor) {
      setFailedFollowUp(null)
      return null
    }
    if (isContentConfirmedSynced(data, job) || (!next.fieldsSucceeded && !isMatchingFieldsSuccess(job, next.jobId))) {
      clearFollowUp(actor)
      return null
    }
    return submitFollowUp({ ...next, fieldsSucceeded: true })
  }, [bugId, clearFollowUp, data, followUpPending, job, submitFollowUp])

  function requestId(type: string, body: object) {
    const input = JSON.stringify({ bugId, type, body })
    if (request.current?.input !== input) request.current = { input, id: randomId() }
    return request.current.id
  }

  async function submitSync(body: Partial<BugZentaoPushPayload> = {}) {
    const result = await bugsApi.submitBugZentaoSync(bugId, {
      ...body, requestId: requestId('sync', body),
    })
    request.current = null
    return result
  }

  async function submitFields(body: BugZentaoUpdatePayload) {
    const result = await bugsApi.submitBugZentaoFields(bugId, {
      ...body, requestId: requestId('fields', body),
    })
    request.current = null
    return result
  }

  const actor = getAuthenticatedUserId()
  const followUpRetry = failedFollowUp && failedFollowUp.actor === actor && !isContentConfirmedSynced(data, job)
    ? { requestId: failedFollowUp.requestId, errorMessage: failedFollowUp.errorMessage } : null
  return { query, submitSync, submitFields, accepted, followUpPending, followUpRetry, retryFollowUp }
}
