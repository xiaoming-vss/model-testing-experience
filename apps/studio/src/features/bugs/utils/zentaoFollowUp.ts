import { randomId } from '@/shared/utils/crypto'
import type { BugZentaoJob, BugZentaoPush } from '../types'
import { isZentaoJobActive } from './zentaoJobs'

export const DEFAULT_FOLLOW_UP_RETRY_MESSAGE = '附件和正文图片续同步未确认完成，请点击重试继续同步'
export const UNVERIFIED_FOLLOW_UP_NOTICE =
  '原字段修改任务结果已被后续任务覆盖，未确认成功前不会自动续同步；请先核对远端字段，如需补传附件或正文图片可使用下方推送入口。'

export type ZentaoFollowUp = {
  actor: string | null
  jobId: string
  requestId: string
  started: boolean
  fieldsSucceeded?: boolean
  errorMessage?: string
}

export type ZentaoSubmissionConfirmation = {
  actor: string | null
  bugId: string
  epoch: number
  token: number
  syncAfterFields: boolean
  followUpRequestId: string | null
}

export type FailedFollowUp = {
  actor: string | null
  jobId: string
  requestId: string
  errorMessage: string
}

let nextConfirmationToken = 0
const latestConfirmationByKey = new Map<string, number>()
const listenersByKey = new Map<string, Set<() => void>>()
const unpersistedKeys = new Set<string>()

function key(actor: string, bugId: string) {
  return `mtx:zentao-follow-up:${encodeURIComponent(actor)}:${encodeURIComponent(bugId)}`
}

function confirmationKey(actor: string | null, bugId: string) {
  return `${encodeURIComponent(actor ?? '')}:${encodeURIComponent(bugId)}`
}

function notifyFollowUpListeners(actor: string | null, bugId: string) {
  if (!actor) return
  const listeners = listenersByKey.get(confirmationKey(actor, bugId))
  listeners?.forEach((listener) => listener())
}

/** 订阅同一 (actor, bugId) 的确认落盘事件，唤醒已重开但轮询已停的当前实例重新核对续同步。 */
export function subscribeFollowUp(actor: string | null, bugId: string, listener: () => void) {
  if (!actor) return () => undefined
  const mapKey = confirmationKey(actor, bugId)
  let listeners = listenersByKey.get(mapKey)
  if (!listeners) {
    listeners = new Set()
    listenersByKey.set(mapKey, listeners)
  }
  listeners.add(listener)
  return () => {
    const current = listenersByKey.get(mapKey)
    if (!current) return
    current.delete(listener)
    if (current.size === 0) listenersByKey.delete(mapKey)
  }
}

function writeFollowUpStorage(actor: string | null, bugId: string, value: ZentaoFollowUp | null) {
  if (!actor) return
  const mapKey = confirmationKey(actor, bugId)
  try {
    if (value) {
      sessionStorage.setItem(key(actor, bugId), JSON.stringify({
        jobId: value.jobId,
        requestId: value.requestId,
        ...(value.fieldsSucceeded ? { fieldsSucceeded: true } : {}),
        ...(value.errorMessage ? { errorMessage: value.errorMessage } : {}),
      }))
    } else sessionStorage.removeItem(key(actor, bugId))
    unpersistedKeys.delete(mapKey)
  } catch {
    if (value) unpersistedKeys.add(mapKey)
    else unpersistedKeys.delete(mapKey)
  }
}

/** 在用户确认提交时冻结本次确认归属令牌；新确认或外部写入都会递增令牌使旧回执失效。 */
export function claimFollowUpConfirmation(actor: string | null, bugId: string): number {
  const token = ++nextConfirmationToken
  latestConfirmationByKey.set(confirmationKey(actor, bugId), token)
  return token
}

/** 仅当本次确认仍拥有 (actor, bugId) 最新令牌时持久化，允许离页后迟到首次 202 落盘且不覆盖新确认。 */
export function commitConfirmationFollowUp(
  actor: string | null,
  bugId: string,
  token: number,
  value: ZentaoFollowUp | null,
): boolean {
  const mapKey = confirmationKey(actor, bugId)
  if (latestConfirmationByKey.get(mapKey) !== token) return false
  latestConfirmationByKey.set(mapKey, ++nextConfirmationToken)
  writeFollowUpStorage(actor, bugId, value)
  notifyFollowUpListeners(actor, bugId)
  return true
}

export function readFollowUp(actor: string | null, bugId: string): ZentaoFollowUp | null {
  if (!actor) return null
  try {
    const value: unknown = JSON.parse(sessionStorage.getItem(key(actor, bugId)) ?? 'null')
    if (!value || typeof value !== 'object' || !('jobId' in value) || !('requestId' in value)) return null
    if (typeof value.jobId !== 'string' || typeof value.requestId !== 'string'
      || !/^[A-Za-z0-9_.:-]{1,128}$/.test(value.jobId)
      || !/^[A-Za-z0-9_.:-]{1,128}$/.test(value.requestId)) return null
    const fieldsSucceeded = 'fieldsSucceeded' in value && value.fieldsSucceeded === true
    const errorMessage = 'errorMessage' in value && typeof value.errorMessage === 'string' && value.errorMessage.trim()
      ? value.errorMessage.trim().slice(0, 500)
      : undefined
    return {
      actor,
      jobId: value.jobId,
      requestId: value.requestId,
      started: fieldsSucceeded,
      fieldsSucceeded,
      ...(errorMessage ? { errorMessage } : {}),
    }
  } catch { return null }
}

export function saveFollowUp(actor: string | null, bugId: string, value: ZentaoFollowUp | null) {
  latestConfirmationByKey.set(confirmationKey(actor, bugId), ++nextConfirmationToken)
  writeFollowUpStorage(actor, bugId, value)
}

/** 调和存储中最新归属记录与本地请求状态：同 requestId 保留本地去重/在途/失败状态，不同则切换到存储中较新记录。 */
export function reconcileFollowUp(
  local: ZentaoFollowUp | null,
  actor: string | null,
  bugId: string,
): ZentaoFollowUp | null {
  if (!actor) return local?.actor === null ? local : null
  const stored = readFollowUp(actor, bugId)
  if (stored) {
    if (local && local.actor === stored.actor && local.requestId === stored.requestId) return local
    return stored
  }
  if (local && local.actor === actor && unpersistedKeys.has(confirmationKey(actor, bugId))) return local
  return null
}

export function isFollowUpSuperseded(actor: string | null, bugId: string, expectedRequestId: string) {
  if (!actor) return false
  const stored = readFollowUp(actor, bugId)
  return Boolean(stored && stored.requestId !== expectedRequestId)
}

/** 仅当持久化记录仍归属同一 (actor, bugId, requestId) 时才更新，防止旧续同步失败覆盖新确认。 */
export function updateFollowUpIfOwned(
  actor: string | null,
  bugId: string,
  expectedRequestId: string,
  next: ZentaoFollowUp,
): boolean {
  if (!actor || next.actor !== actor) return false
  const stored = readFollowUp(actor, bugId)
  if (!stored || stored.requestId !== expectedRequestId) return false
  writeFollowUpStorage(actor, bugId, next)
  return true
}

/** 仅当持久化记录仍归属同一 (actor, bugId, requestId) 时才清除，防止旧续同步成功删掉新确认。 */
export function clearFollowUpIfOwned(
  actor: string | null,
  bugId: string,
  expectedRequestId: string,
): boolean {
  if (!actor) return false
  const stored = readFollowUp(actor, bugId)
  if (!stored || stored.requestId !== expectedRequestId) return false
  writeFollowUpStorage(actor, bugId, null)
  return true
}

export function isMatchingFieldsSuccess(job: BugZentaoJob | null | undefined, jobId: string) {
  return Boolean(job && job.jobId === jobId && job.taskType === 'zentao_bug_fields_update' && job.jobStatus === 'succeeded')
}

export function isMatchingFieldsVeto(job: BugZentaoJob | null | undefined, jobId: string) {
  return Boolean(job && job.jobId === jobId && !isZentaoJobActive(job) && job.jobStatus !== 'succeeded')
}

export function isContentConfirmedSynced(data?: BugZentaoPush | null, job?: BugZentaoJob | null) {
  if (!data || data.status !== 'succeeded') return false
  const incomplete = (status?: string) => Boolean(status && !['none', 'succeeded'].includes(status))
  if (incomplete(data.attachmentStatus) || incomplete(data.descriptionStatus)) return false
  if (job?.taskType === 'zentao_bug_sync' && job.jobStatus === 'succeeded') return true
  return data.attachmentStatus === 'succeeded' || data.descriptionStatus === 'succeeded'
}

export function classifyFollowUpState(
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
  // 原字段任务终态尚未观察到且当前任务为无关任务：保留待核对记录，禁止解锁续同步。
  return 'unverified' as const
}

export function restoreFailedFollowUp(previous: FailedFollowUp | null, next: ZentaoFollowUp): FailedFollowUp {
  if (previous && previous.actor === next.actor && previous.requestId === next.requestId) return previous
  return {
    actor: next.actor,
    jobId: next.jobId,
    requestId: next.requestId,
    errorMessage: next.errorMessage ?? DEFAULT_FOLLOW_UP_RETRY_MESSAGE,
  }
}

export function buildConfirmedFollowUp(
  result: BugZentaoJob,
  confirmation: ZentaoSubmissionConfirmation,
): ZentaoFollowUp | null {
  if (!confirmation.syncAfterFields || !confirmation.followUpRequestId) return null
  return {
    actor: confirmation.actor,
    jobId: result.jobId,
    requestId: confirmation.followUpRequestId,
    started: false,
  }
}

export function resolveAcceptedTarget(
  result: BugZentaoJob,
  target: boolean | ZentaoSubmissionConfirmation,
  bugId: string,
  currentActor: string | null,
) {
  if (typeof target === 'boolean') {
    return {
      isBool: true as const, ownerActor: currentActor, ownerBugId: bugId, syncAfterFields: target,
      nextFollowUp: target ? { actor: currentActor, jobId: result.jobId, requestId: randomId(), started: false } : null,
    }
  }
  return {
    isBool: false as const, ownerActor: target.actor, ownerBugId: target.bugId,
    syncAfterFields: target.syncAfterFields, nextFollowUp: buildConfirmedFollowUp(result, target),
    token: target.token, epoch: target.epoch,
  }
}

/** 延迟 202 落盘后若当前缓存尚未体现新字段任务，触发一次按 (actor, bugId, requestId) 去重的针对性重查。 */
export function shouldProbeFollowUp(
  data: BugZentaoPush,
  job: BugZentaoJob | null | undefined,
  next: ZentaoFollowUp,
  actor: string | null,
  notified: boolean,
  alreadyProbed: boolean,
) {
  return Boolean(
    notified && !alreadyProbed && next.actor === actor
    && !next.fieldsSucceeded && !isContentConfirmedSynced(data, job)
    && job?.jobId !== next.jobId,
  )
}

export function buildFollowUpViews(
  data: BugZentaoPush | undefined,
  job: BugZentaoJob | null | undefined,
  actor: string | null,
  failedFollowUp: FailedFollowUp | null,
  unverifiedFollowUp: { actor: string | null; jobId: string; requestId: string } | null,
) {
  const synced = isContentConfirmedSynced(data, job)
  return {
    followUpRetry: failedFollowUp && failedFollowUp.actor === actor && !synced
      ? { requestId: failedFollowUp.requestId, errorMessage: failedFollowUp.errorMessage } : null,
    followUpUnverified: unverifiedFollowUp && unverifiedFollowUp.actor === actor && !synced
      ? { jobId: unverifiedFollowUp.jobId, requestId: unverifiedFollowUp.requestId, message: UNVERIFIED_FOLLOW_UP_NOTICE } : null,
  }
}
