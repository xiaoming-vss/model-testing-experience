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
  buildConfirmedFollowUp,
  claimFollowUpConfirmation,
  classifyFollowUpState,
  clearFollowUpIfOwned,
  commitConfirmationFollowUp,
  isContentConfirmedSynced,
  isFollowUpSuperseded,
  isMatchingFieldsSuccess,
  isMatchingFieldsVeto,
  readFollowUp,
  restoreFailedFollowUp,
  saveFollowUp,
  subscribeFollowUp,
  UNVERIFIED_FOLLOW_UP_NOTICE,
  updateFollowUpIfOwned,
  type FailedFollowUp,
  type ZentaoFollowUp,
  type ZentaoSubmissionConfirmation,
} from '../utils/zentaoFollowUp'

export type { ZentaoSubmissionConfirmation }

type UnverifiedFollowUp = { actor: string | null; jobId: string; requestId: string }
type InstanceState = { bugId: string; mounted: boolean; epoch: number }

function isInstanceLive(state: InstanceState, bugId: string, epoch: number) {
  return state.mounted && state.bugId === bugId && state.epoch === epoch
}

function notifyJobFinished(job: BugZentaoJob) {
  if (job.jobStatus === 'succeeded') message.success(zentaoJobLabel(job))
  else if (job.jobStatus === 'failed') message.error(zentaoJobLabel(job))
  else message.warning(zentaoJobLabel(job))
}

function evaluateFollowUpOutcome(
  instance: InstanceState,
  ownerActor: string | null,
  ownerBugId: string,
  ownerEpoch: number,
  requestId: string,
  storeMatched: boolean,
  currentFollowUp: ZentaoFollowUp | null,
) {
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
  const request = useRef<{ input: string; id: string } | null>(null)
  const seen = useRef(new Map<string, BugZentaoJob['jobStatus']>())
  const followUp = useRef<ZentaoFollowUp | null>(null)
  const instanceRef = useRef<InstanceState>({ bugId, mounted: true, epoch: 0 })
  const followUpPendingRef = useRef(false)
  const [followUpPending, setFollowUpPending] = useState(false)
  const [failedFollowUp, setFailedFollowUp] = useState<FailedFollowUp | null>(null)
  const [unverifiedFollowUp, setUnverifiedFollowUp] = useState<UnverifiedFollowUp | null>(null)
  const [followUpRev, setFollowUpRev] = useState(0)
  const actor = getAuthenticatedUserId()
  useEffect(() => subscribeFollowUp(actor, bugId, () => setFollowUpRev((rev) => rev + 1)), [actor, bugId])
  const query = useQuery({
    queryKey: ['bugZentaoPush', bugId],
    queryFn: () => bugsApi.getBugZentaoPush(bugId),
    refetchInterval: (q) => zentaoPollingInterval(q.state.data),
  })
  const data = query.data
  const job = data?.activeJob ?? data?.latestJob

  const beginConfirmation = useCallback((syncAfterFields: boolean): ZentaoSubmissionConfirmation => {
    const actor = getAuthenticatedUserId()
    return {
      actor, bugId, epoch: instanceRef.current.epoch,
      token: claimFollowUpConfirmation(actor, bugId),
      syncAfterFields, followUpRequestId: syncAfterFields ? randomId() : null,
    }
  }, [bugId])

  const accepted = useCallback((result: BugZentaoJob, target: boolean | ZentaoSubmissionConfirmation = false) => {
    const isBool = typeof target === 'boolean'
    const ownerActor = isBool ? getAuthenticatedUserId() : target.actor
    const ownerBugId = isBool ? bugId : target.bugId
    const syncAfterFields = isBool ? target : target.syncAfterFields
    const nextFollowUp = isBool
      ? (target ? { actor: ownerActor, jobId: result.jobId, requestId: randomId(), started: false } : null)
      : buildConfirmedFollowUp(result, target)
    if (isBool) {
      if (!instanceRef.current.mounted || instanceRef.current.bugId !== bugId) return false
      saveFollowUp(ownerActor, ownerBugId, nextFollowUp)
    } else {
      if (!commitConfirmationFollowUp(ownerActor, ownerBugId, target.token, nextFollowUp)) return false
      if (!isInstanceLive(instanceRef.current, ownerBugId, target.epoch) || getAuthenticatedUserId() !== ownerActor) return false
    }
    seen.current.set(result.jobId, result.jobStatus)
    followUp.current = nextFollowUp
    followUpPendingRef.current = false
    setFollowUpPending(false); setFailedFollowUp(null); setUnverifiedFollowUp(null)
    applyAcceptedJobCache(client, ownerBugId, result, syncAfterFields)
    return true
  }, [bugId, client])

  const submitFollowUp = useCallback(async (target: ZentaoFollowUp) => {
    const ownerActor = getAuthenticatedUserId()
    const ownerBugId = bugId
    const ownerEpoch = instanceRef.current.epoch
    if (!target.fieldsSucceeded || target.actor !== ownerActor || isFollowUpSuperseded(ownerActor, ownerBugId, target.requestId)) return null
    const nextTarget: ZentaoFollowUp = { ...target, started: true, fieldsSucceeded: true, errorMessage: undefined }
    followUp.current = nextTarget
    updateFollowUpIfOwned(ownerActor, ownerBugId, target.requestId, nextTarget)
    request.current = { input: JSON.stringify({ bugId: ownerBugId, type: 'sync', body: {} }), id: target.requestId }
    followUpPendingRef.current = true
    setFollowUpPending(true); setFailedFollowUp(null); setUnverifiedFollowUp(null)
    try {
      const result = await bugsApi.submitBugZentaoSync(ownerBugId, { requestId: target.requestId })
      const owned = !isFollowUpSuperseded(ownerActor, ownerBugId, target.requestId) && clearFollowUpIfOwned(ownerActor, ownerBugId, target.requestId)
      const verdict = evaluateFollowUpOutcome(instanceRef.current, ownerActor, ownerBugId, ownerEpoch, target.requestId, owned, followUp.current)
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
      const verdict = evaluateFollowUpOutcome(instanceRef.current, ownerActor, ownerBugId, ownerEpoch, target.requestId, updated, followUp.current)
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
      setFollowUpPending(false); setFailedFollowUp(null); setUnverifiedFollowUp(null)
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
    followUp.current = null; setFailedFollowUp(null); setUnverifiedFollowUp(null)
  }, [bugId])

  useEffect(() => {
    if (!data) return
    const currentActor = getAuthenticatedUserId()
    const next = followUp.current ?? readFollowUp(currentActor, bugId)
    if (!next) { setFailedFollowUp(null); setUnverifiedFollowUp(null); return }
    const action = classifyFollowUpState(data, job, next, currentActor)
    if (action === 'drop-local') { followUp.current = null; setFailedFollowUp(null); setUnverifiedFollowUp(null) }
    else if (action === 'clear') clearFollowUp(currentActor, next.requestId)
    else if (action === 'submit') void submitFollowUp({ ...next, fieldsSucceeded: true })
    else if (action === 'keep' && !next.fieldsSucceeded) { setFailedFollowUp(null); setUnverifiedFollowUp(null) }
    else if (action === 'unverified') { followUp.current = next; setFailedFollowUp(null); setUnverifiedFollowUp({ actor: next.actor, jobId: next.jobId, requestId: next.requestId }) }
    else if (action === 'restore-retry') { followUp.current = next; setUnverifiedFollowUp(null); if (!followUpPendingRef.current) setFailedFollowUp(prev => restoreFailedFollowUp(prev, next)) }
  }, [bugId, clearFollowUp, data, followUpRev, job, submitFollowUp])

  const retryFollowUp = useCallback(async () => {
    if (followUpPending || isZentaoJobActive(job)) return null
    const actor = getAuthenticatedUserId()
    const next = followUp.current ?? readFollowUp(actor, bugId)
    if (!next || next.actor !== actor) { setFailedFollowUp(null); setUnverifiedFollowUp(null); return null }
    if (isContentConfirmedSynced(data, job) || (!next.fieldsSucceeded && isMatchingFieldsVeto(job, next.jobId))) { clearFollowUp(actor, next.requestId); return null }
    if (!next.fieldsSucceeded && !isMatchingFieldsSuccess(job, next.jobId)) return null
    return submitFollowUp({ ...next, fieldsSucceeded: true })
  }, [bugId, clearFollowUp, data, followUpPending, job, submitFollowUp])

  async function submitSync(body: Partial<BugZentaoPushPayload> = {}, targetBugId = bugId) {
    const result = await bugsApi.submitBugZentaoSync(targetBugId, { ...body, requestId: resolveRequestId(request, targetBugId, 'sync', body) })
    request.current = null
    return result
  }

  async function submitFields(body: BugZentaoUpdatePayload, targetBugId = bugId) {
    const result = await bugsApi.submitBugZentaoFields(targetBugId, { ...body, requestId: resolveRequestId(request, targetBugId, 'fields', body) })
    request.current = null
    return result
  }

  const synced = isContentConfirmedSynced(data, job)
  const followUpRetry = failedFollowUp && failedFollowUp.actor === actor && !synced ? { requestId: failedFollowUp.requestId, errorMessage: failedFollowUp.errorMessage } : null
  const followUpUnverified = unverifiedFollowUp && unverifiedFollowUp.actor === actor && !synced ? { jobId: unverifiedFollowUp.jobId, requestId: unverifiedFollowUp.requestId, message: UNVERIFIED_FOLLOW_UP_NOTICE } : null
  return { query, submitSync, submitFields, beginConfirmation, accepted, followUpPending, followUpRetry, followUpUnverified, retryFollowUp }
}
