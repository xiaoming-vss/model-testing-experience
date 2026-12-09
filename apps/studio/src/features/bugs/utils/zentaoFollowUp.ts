export const DEFAULT_FOLLOW_UP_RETRY_MESSAGE = '附件和正文图片续同步未确认完成，请点击重试继续同步'
export const UNVERIFIED_FOLLOW_UP_RETRY_MESSAGE =
  '原字段修改任务已被后续任务覆盖，无法自动确认结果；若字段已更新可点击重试继续同步'

export type ZentaoFollowUp = {
  actor: string | null
  jobId: string
  requestId: string
  started: boolean
  fieldsSucceeded?: boolean
  errorMessage?: string
}

function key(actor: string, bugId: string) {
  return `mtx:zentao-follow-up:${encodeURIComponent(actor)}:${encodeURIComponent(bugId)}`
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
  if (!actor) return
  try {
    if (value) {
      sessionStorage.setItem(key(actor, bugId), JSON.stringify({
        jobId: value.jobId,
        requestId: value.requestId,
        ...(value.fieldsSucceeded ? { fieldsSucceeded: true } : {}),
        ...(value.errorMessage ? { errorMessage: value.errorMessage } : {}),
      }))
    } else sessionStorage.removeItem(key(actor, bugId))
  } catch { /* A disabled session store does not prevent the accepted job from running. */ }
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
  saveFollowUp(actor, bugId, next)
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
  saveFollowUp(actor, bugId, null)
  return true
}
