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
  buildFollowUpViews,
  claimFollowUpConfirmation,
  classifyFollowUpState,
  clearFollowUpIfOwned,
  commitConfirmationFollowUp,
  isContentConfirmedSynced,
  isFollowUpSuperseded,
  isMatchingFieldsSuccess,
  isMatchingFieldsVeto,
  reconcileFollowUp,
  resolveAcceptedTarget,
  restoreFailedFollowUp,
  saveFollowUp,
  shouldProbeFollowUp,
  subscribeFollowUp,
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

function useFollowUpWakeup(actor: string | null, bugId: string) {
  const notifiedKeyRef = useRef<string | null>(null)
  const refetchedFollowUpRef = useRef(new Set<string>())
  const [followUpRev, setFollowUpRev] = useState(0)
  const bumpRev = useCallback(() => setFollowUpRev((rev) => rev + 1), [])
  useEffect(() => {
    notifiedKeyRef.current = null; refetchedFollowUpRef.current.clear()
    return subscribeFollowUp(actor, bugId, () => { notifiedKeyRef.current = `${actor ?? ''}:${bugId}`; bumpRev() })
  }, [actor, bugId, bumpRev])
  return { notifiedKeyRef, refetchedFollowUpRef, followUpRev, bumpRev }
}

function useJobCompletionNotice(
  bugId: string,
  client: ReturnType<typeof useQueryClient>,
  job: BugZentaoJob | null | undefined,
  seen: { current: Map<string, BugZentaoJob['jobStatus']> },
) {
  useEffect(() => {
    if (!job) return
    const previous = seen.current.get(job.jobId)
    seen.current.set(job.jobId, job.jobStatus)
    if (previous === job.jobStatus || isZentaoJobActive(job)) return
    void client.invalidateQueries({ queryKey: ['bugActivities', bugId] })
    if (previous) notifyJobFinished(job)
  }, [bugId, client, job, seen])
}

async function runIdempotentSubmit<TBody extends object>(
  requestRef: { current: { input: string; id: string } | null },
  targetBugId: string,
  type: 'sync' | 'fields',
  body: TBody,
  submit: (bugId: string, payload: TBody & { requestId: string }) => Promise<BugZentaoJob>,
) {
  const result = await submit(targetBugId, { ...body, requestId: resolveRequestId(requestRef, targetBugId, type, body) })
  requestRef.current = null
  return result
}

export function useBugZentaoStatus(bugId: string) {
  const client = useQueryClient()
  const request = useRef<{ input: string; id: string } | null>(null)
  const seen = useRef(new Map<string, BugZentaoJob['jobStatus']>())
  const followUp = useRef<ZentaoFollowUp | null>(null)
  const instanceRef = useRef<InstanceState>({ bugId, mounted: true, epoch: 0 })
  const pendingFollowUpRef = useRef<string | null>(null)
  const [followUpPending, setFollowUpPending] = useState(false)
  const [failedFollowUp, setFailedFollowUp] = useState<FailedFollowUp | null>(null)
  const [unverifiedFollowUp, setUnverifiedFollowUp] = useState<UnverifiedFollowUp | null>(null)
  const actor = getAuthenticatedUserId()
  const { notifiedKeyRef, refetchedFollowUpRef, followUpRev, bumpRev } = useFollowUpWakeup(actor, bugId)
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
    const resolved = resolveAcceptedTarget(result, target, bugId, getAuthenticatedUserId())
    if (resolved.isBool) {
      if (!instanceRef.current.mounted || instanceRef.current.bugId !== bugId) return false
      saveFollowUp(resolved.ownerActor, resolved.ownerBugId, resolved.nextFollowUp)
    } else {
      if (!commitConfirmationFollowUp(resolved.ownerActor, resolved.ownerBugId, resolved.token, resolved.nextFollowUp)) return false
      if (!isInstanceLive(instanceRef.current, resolved.ownerBugId, resolved.epoch) || getAuthenticatedUserId() !== resolved.ownerActor) return false
    }
    seen.current.set(result.jobId, result.jobStatus)
    followUp.current = resolved.nextFollowUp
    pendingFollowUpRef.current = null
    setFollowUpPending(false); setFailedFollowUp(null); setUnverifiedFollowUp(null)
    applyAcceptedJobCache(client, resolved.ownerBugId, result, resolved.syncAfterFields)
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
    pendingFollowUpRef.current = target.requestId
    setFollowUpPending(true); setFailedFollowUp(null); setUnverifiedFollowUp(null)
    try {
      const result = await bugsApi.submitBugZentaoSync(ownerBugId, { requestId: target.requestId })
      const owned = !isFollowUpSuperseded(ownerActor, ownerBugId, target.requestId) && clearFollowUpIfOwned(ownerActor, ownerBugId, target.requestId)
      const verdict = evaluateFollowUpOutcome(instanceRef.current, ownerActor, ownerBugId, ownerEpoch, target.requestId, owned, followUp.current)
      if (verdict !== 'apply') {
        if (verdict === 'stale' && pendingFollowUpRef.current === target.requestId) { pendingFollowUpRef.current = null; setFollowUpPending(false) }
        return result
      }
      accepted(result)
      return result
    } catch (error: unknown) {
      const errorMessage = getErrorMessage(error)
      const persistedFailure: ZentaoFollowUp = { ...nextTarget, errorMessage }
      const updated = updateFollowUpIfOwned(ownerActor, ownerBugId, target.requestId, persistedFailure)
      const verdict = evaluateFollowUpOutcome(instanceRef.current, ownerActor, ownerBugId, ownerEpoch, target.requestId, updated, followUp.current)
      if (verdict !== 'apply') {
        if (verdict === 'stale' && pendingFollowUpRef.current === target.requestId) { pendingFollowUpRef.current = null; setFollowUpPending(false) }
        return null
      }
      followUp.current = persistedFailure
      if (pendingFollowUpRef.current === target.requestId) { pendingFollowUpRef.current = null; setFollowUpPending(false) }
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
      request.current = null
      followUp.current = null
      pendingFollowUpRef.current = null
      setFollowUpPending(false); setFailedFollowUp(null); setUnverifiedFollowUp(null)
    }
  }, [bugId])

  useJobCompletionNotice(bugId, client, job, seen)

  const clearFollowUp = useCallback((ownerActor: string | null, expectedRequestId?: string) => {
    if (expectedRequestId) clearFollowUpIfOwned(ownerActor, bugId, expectedRequestId)
    else saveFollowUp(ownerActor, bugId, null)
    followUp.current = null
    if (!expectedRequestId || pendingFollowUpRef.current === expectedRequestId) { pendingFollowUpRef.current = null; setFollowUpPending(false) }
    setFailedFollowUp(null); setUnverifiedFollowUp(null)
  }, [bugId])

  const syncFollowUp = useCallback((currentActor: string | null) => {
    const next = reconcileFollowUp(followUp.current, currentActor, bugId)
    const changed = followUp.current?.requestId !== next?.requestId || followUp.current?.actor !== next?.actor
    followUp.current = next
    if (changed) {
      if (pendingFollowUpRef.current && pendingFollowUpRef.current !== next?.requestId) { pendingFollowUpRef.current = null; setFollowUpPending(false) }
      setFailedFollowUp(null); setUnverifiedFollowUp(null)
    }
    return next
  }, [bugId])

  useEffect(() => {
    if (!data) return
    const currentActor = getAuthenticatedUserId()
    const next = syncFollowUp(currentActor)
    if (!next) { setFailedFollowUp(null); setUnverifiedFollowUp(null); return }
    const scopeKey = `${currentActor ?? ''}:${bugId}`
    const probeKey = `${scopeKey}:${next.requestId}`
    if (shouldProbeFollowUp(data, job, next, currentActor, notifiedKeyRef.current === scopeKey, refetchedFollowUpRef.current.has(probeKey))) {
      refetchedFollowUpRef.current.add(probeKey)
      void client.invalidateQueries({ queryKey: ['bugZentaoPush', bugId], exact: true }).finally(() => {
        if (instanceRef.current.mounted && instanceRef.current.bugId === bugId) bumpRev()
      })
      return
    }
    const action = classifyFollowUpState(data, job, next, currentActor)
    if (action === 'drop-local') { followUp.current = null; setFailedFollowUp(null); setUnverifiedFollowUp(null) }
    else if (action === 'clear') clearFollowUp(currentActor, next.requestId)
    else if (action === 'submit') void submitFollowUp({ ...next, fieldsSucceeded: true })
    else if (action === 'keep' && !next.fieldsSucceeded) { setFailedFollowUp(null); setUnverifiedFollowUp(null) }
    else if (action === 'unverified') { setFailedFollowUp(null); setUnverifiedFollowUp({ actor: next.actor, jobId: next.jobId, requestId: next.requestId }) }
    else if (action === 'restore-retry') { setUnverifiedFollowUp(null); if (pendingFollowUpRef.current !== next.requestId) setFailedFollowUp(prev => restoreFailedFollowUp(prev, next)) }
  }, [bugId, bumpRev, clearFollowUp, client, data, followUpRev, job, notifiedKeyRef, refetchedFollowUpRef, submitFollowUp, syncFollowUp])

  const retryFollowUp = useCallback(async () => {
    const currentActor = getAuthenticatedUserId()
    const next = syncFollowUp(currentActor)
    if (!next || next.actor !== currentActor) { setFailedFollowUp(null); setUnverifiedFollowUp(null); return null }
    if (pendingFollowUpRef.current === next.requestId || isZentaoJobActive(job)) return null
    if (isContentConfirmedSynced(data, job) || (!next.fieldsSucceeded && isMatchingFieldsVeto(job, next.jobId))) { clearFollowUp(currentActor, next.requestId); return null }
    if (!next.fieldsSucceeded && !isMatchingFieldsSuccess(job, next.jobId)) return null
    return submitFollowUp({ ...next, fieldsSucceeded: true })
  }, [clearFollowUp, data, job, submitFollowUp, syncFollowUp])

  const submitSync = (body: Partial<BugZentaoPushPayload> = {}, targetBugId = bugId) =>
    runIdempotentSubmit(request, targetBugId, 'sync', body, bugsApi.submitBugZentaoSync)
  const submitFields = (body: BugZentaoUpdatePayload, targetBugId = bugId) =>
    runIdempotentSubmit(request, targetBugId, 'fields', body, bugsApi.submitBugZentaoFields)
  const { followUpRetry, followUpUnverified } = buildFollowUpViews(data, job, actor, failedFollowUp, unverifiedFollowUp)
  return { query, submitSync, submitFields, beginConfirmation, accepted, followUpPending, followUpRetry, followUpUnverified, retryFollowUp }
}
