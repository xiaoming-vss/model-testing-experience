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
  clearFollowUpIfOwned,
  DEFAULT_FOLLOW_UP_RETRY_MESSAGE,
  isFollowUpSuperseded,
  readFollowUp,
  saveFollowUp,
  UNVERIFIED_FOLLOW_UP_RETRY_MESSAGE,
  updateFollowUpIfOwned,
  type ZentaoFollowUp,
} from '../utils/zentaoFollowUp'

type FailedFollowUp = {
  actor: string | null
  jobId: string
  requestId: string
  errorMessage: string
}

type InstanceState = { bugId: string; mounted: boolean; epoch: number }

function isInstanceLive(state: InstanceState, bugId: string, epoch: number) {
  return state.mounted && state.bugId === bugId && state.epoch === epoch
}

function isMatchingFieldsVeto(job: BugZentaoJob | null | undefined, jobId: string) {
  return Boolean(job && job.jobId === jobId && !isZentaoJobActive(job) && job.jobStatus !== 'succeeded')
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
  if (isContentConfirmedSynced(data, job)) return 'clear' as const
  if (next.fieldsSucceeded) return 'restore-retry' as const
  if (!job) return 'keep' as const
  if (next.jobId === job.jobId) {
    if (isZentaoJobActive(job)) return 'keep' as const
    if (job.jobStatus !== 'succeeded') return 'clear' as const
    return next.started ? ('keep' as const) : ('submit' as const)
  }
  // 原字段任务终态尚未观察到且当前任务为无关任务：保留原 requestId，不盲目自动续同步也不清除。
  return 'restore-unverified' as const
}

function restoreFailedFollowUp(
  previous: FailedFollowUp | null,
  next: ZentaoFollowUp,
  fallbackMessage = DEFAULT_FOLLOW_UP_RETRY_MESSAGE,
): FailedFollowUp {
  if (previous && previous.actor === next.actor && previous.requestId === next.requestId) return previous
  return {
    actor: next.actor,
    jobId: next.jobId,
    requestId: next.requestId,
    errorMessage: next.errorMessage ?? fallbackMessage,
  }
}

function notifyJobFinished(job: BugZentaoJob) {
  if (job.jobStatus === 'succeeded') message.success(zentaoJobLabel(job))
  else if (job.jobStatus === 'failed') message.error(zentaoJobLabel(job))
  else message.warning(zentaoJobLabel(job))
}

function canApplyFollowUpOutcome({
  instance,
  ownerActor,
  ownerBugId,
  ownerEpoch,
  requestId,
  storeMatched,
  currentFollowUp,
}: {
  instance: InstanceState
  ownerActor: string | null
  ownerBugId: string
  ownerEpoch: number
  requestId: string
  storeMatched: boolean
  currentFollowUp: ZentaoFollowUp | null
}) {
  if (!isInstanceLive(instance, ownerBugId, ownerEpoch) || getAuthenticatedUserId() !== ownerActor) {
    return 'inactive' as const
  }
  if (isFollowUpSuperseded(ownerActor, ownerBugId, requestId) || (!storeMatched && currentFollowUp?.requestId !== requestId)) {
    return 'stale' as const
  }
  return 'apply' as const
}

function applyAcceptedJobCache(
  client: ReturnType<typeof useQueryClient>,
  bugId: string,
  result: BugZentaoJob,
  syncAfterFields: boolean,
) {
  client.setQueryData<BugZentaoPush>(['bugZentaoPush', bugId], (current) => current && ({
    ...current, ready: false, activeJob: result, latestJob: result,
  }))
  message.info(syncAfterFields
    ? '已提交版本和指派人修改，完成后将继续同步附件和正文图片'
    : '已提交，执行结果将自动更新')
  void client.invalidateQueries({ queryKey: ['bugZentaoPush', bugId] })
}

function resolveRequestId(
  requestRef: { current: { input: string; id: string } | null },
  bugId: string,
  type: string,
  body: object,
) {
  const input = JSON.stringify({ bugId, type, body })
  if (requestRef.current?.input !== input) requestRef.current = { input, id: randomId() }
  return requestRef.current.id
}

export function useBugZentaoStatus(bugId: string) {
  const client = useQueryClient()
  const queryKey = ['bugZentaoPush', bugId]
  const request = useRef<{ input: string; id: string } | null>(null)
  const seen = useRef(new Map<string, BugZentaoJob['jobStatus']>())
  const followUp = useRef<ZentaoFollowUp | null>(null)
  const instanceRef = useRef<InstanceState>({ bugId, mounted: true, epoch: 0 })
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
    if (!instanceRef.current.mounted || instanceRef.current.bugId !== bugId) return
    seen.current.set(result.jobId, result.jobStatus)
    const actor = getAuthenticatedUserId()
    followUp.current = syncAfterFields
      ? { actor, jobId: result.jobId, requestId: randomId(), started: false } : null
    saveFollowUp(actor, bugId, followUp.current)
    followUpPendingRef.current = false
    setFollowUpPending(false)
    setFailedFollowUp(null)
    applyAcceptedJobCache(client, bugId, result, syncAfterFields)
  }, [bugId, client])

  const submitFollowUp = useCallback(async (target: ZentaoFollowUp) => {
    const ownerActor = getAuthenticatedUserId()
    const ownerBugId = bugId
    const ownerEpoch = instanceRef.current.epoch
    if (target.actor !== ownerActor || isFollowUpSuperseded(ownerActor, ownerBugId, target.requestId)) {
      return null
    }
    const nextTarget: ZentaoFollowUp = { ...target, started: true, fieldsSucceeded: true, errorMessage: undefined }
    followUp.current = nextTarget
    updateFollowUpIfOwned(ownerActor, ownerBugId, target.requestId, nextTarget)
    request.current = { input: JSON.stringify({ bugId: ownerBugId, type: 'sync', body: {} }), id: target.requestId }
    followUpPendingRef.current = true
    setFollowUpPending(true)
    setFailedFollowUp(null)
    try {
      const result = await bugsApi.submitBugZentaoSync(ownerBugId, { requestId: target.requestId })
      const owned = !isFollowUpSuperseded(ownerActor, ownerBugId, target.requestId)
        && clearFollowUpIfOwned(ownerActor, ownerBugId, target.requestId)
      const verdict = canApplyFollowUpOutcome({
        instance: instanceRef.current, ownerActor, ownerBugId, ownerEpoch,
        requestId: target.requestId, storeMatched: owned, currentFollowUp: followUp.current,
      })
      if (verdict !== 'apply') {
        if (verdict === 'stale') { followUpPendingRef.current = false; setFollowUpPending(false) }
        return result
      }
      request.current = null
      accepted(result)
      return result
    } catch (error: unknown) {
      const errorMessage = getErrorMessage(error)
      const persistedFailure: ZentaoFollowUp = { ...nextTarget, errorMessage }
      const updated = updateFollowUpIfOwned(ownerActor, ownerBugId, target.requestId, persistedFailure)
      const verdict = canApplyFollowUpOutcome({
        instance: instanceRef.current, ownerActor, ownerBugId, ownerEpoch,
        requestId: target.requestId, storeMatched: updated, currentFollowUp: followUp.current,
      })
      if (verdict !== 'apply') {
        if (verdict === 'stale') { followUpPendingRef.current = false; setFollowUpPending(false) }
        return null
      }
      followUp.current = persistedFailure
      followUpPendingRef.current = false
      setFollowUpPending(false)
      setFailedFollowUp(restoreFailedFollowUp(null, persistedFailure))
      message.error(errorMessage)
      void client.invalidateQueries({ queryKey: ['bugZentaoPush', ownerBugId] })
      return null
    }
  }, [accepted, bugId, client])

  useEffect(() => {
    const nextEpoch = instanceRef.current.epoch + 1
    instanceRef.current = { bugId, mounted: true, epoch: nextEpoch }
    return () => {
      instanceRef.current = { bugId, mounted: false, epoch: nextEpoch + 1 }
      followUp.current = null
      followUpPendingRef.current = false
      setFollowUpPending(false)
      setFailedFollowUp(null)
    }
  }, [bugId])

  useEffect(() => {
    if (!job) return
    const previous = seen.current.get(job.jobId)
    seen.current.set(job.jobId, job.jobStatus)
    if (previous === job.jobStatus || isZentaoJobActive(job)) return
    void client.invalidateQueries({ queryKey: ['bugActivities', bugId] })
    if (previous) notifyJobFinished(job)
  }, [bugId, client, job])

  const clearFollowUp = useCallback((actor: string | null, expectedRequestId?: string) => {
    if (expectedRequestId) clearFollowUpIfOwned(actor, bugId, expectedRequestId)
    else saveFollowUp(actor, bugId, null)
    followUp.current = null
    setFailedFollowUp(null)
  }, [bugId])

  useEffect(() => {
    if (!data) return
    const actor = getAuthenticatedUserId()
    const next = followUp.current ?? readFollowUp(actor, bugId)
    if (!next) { setFailedFollowUp(null); return }
    const action = classifyFollowUpState(data, job, next, actor)
    if (action === 'drop-local') { followUp.current = null; setFailedFollowUp(null) }
    else if (action === 'clear') clearFollowUp(actor, next.requestId)
    else if (action === 'submit') void submitFollowUp({ ...next, fieldsSucceeded: true })
    else if (action === 'keep' && !next.fieldsSucceeded) setFailedFollowUp(null)
    else if (action === 'restore-retry' || action === 'restore-unverified') {
      followUp.current = next
      if (!followUpPendingRef.current) {
        const fallback = action === 'restore-unverified' ? UNVERIFIED_FOLLOW_UP_RETRY_MESSAGE : DEFAULT_FOLLOW_UP_RETRY_MESSAGE
        setFailedFollowUp(previous => restoreFailedFollowUp(previous, next, fallback))
      }
    }
  }, [bugId, clearFollowUp, data, job, submitFollowUp])

  const retryFollowUp = useCallback(async () => {
    if (followUpPending || isZentaoJobActive(job)) return null
    const actor = getAuthenticatedUserId()
    const next = followUp.current ?? readFollowUp(actor, bugId)
    if (!next || next.actor !== actor) { setFailedFollowUp(null); return null }
    if (isContentConfirmedSynced(data, job) || (!next.fieldsSucceeded && isMatchingFieldsVeto(job, next.jobId))) {
      clearFollowUp(actor, next.requestId)
      return null
    }
    return submitFollowUp({ ...next, fieldsSucceeded: true })
  }, [bugId, clearFollowUp, data, followUpPending, job, submitFollowUp])

  async function submitSync(body: Partial<BugZentaoPushPayload> = {}) {
    const result = await bugsApi.submitBugZentaoSync(bugId, { ...body, requestId: resolveRequestId(request, bugId, 'sync', body) })
    request.current = null
    return result
  }

  async function submitFields(body: BugZentaoUpdatePayload) {
    const result = await bugsApi.submitBugZentaoFields(bugId, { ...body, requestId: resolveRequestId(request, bugId, 'fields', body) })
    request.current = null
    return result
  }

  const actor = getAuthenticatedUserId()
  const followUpRetry = failedFollowUp && failedFollowUp.actor === actor && !isContentConfirmedSynced(data, job)
    ? { requestId: failedFollowUp.requestId, errorMessage: failedFollowUp.errorMessage } : null
  return { query, submitSync, submitFields, accepted, followUpPending, followUpRetry, retryFollowUp }
}
