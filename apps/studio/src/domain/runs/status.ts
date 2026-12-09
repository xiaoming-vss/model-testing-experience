/** Shared run status vocabulary; backend values come from control-plane core/enums.py. */
export const RUN_ACTIVE_STATUSES = ['pending', 'queued', 'claimed', 'running', 'waiting_review'] as const
/** Worker still owns the run; deletion is rejected while any of these is set. */
export const RUN_WORKER_STATUSES = ['pending', 'queued', 'claimed', 'running'] as const
export const RUN_STOPPABLE_STATUSES = ['pending', 'queued', 'claimed', 'running'] as const
/**
 * 非终态：页面拿到这些状态要继续轮询。
 * 比 `RUN_ACTIVE_STATUSES` 多 `stopping`（停止中仍会回传终态），少 `waiting_review`（只有 AI 任务会用）。
 */
export const RUN_POLLING_STATUSES = ['pending', 'queued', 'claimed', 'running', 'stopping'] as const

export type RunStatusMeta = {
  label: string
  color: string
  tone: 'processing' | 'success' | 'error' | 'muted'
}

const RUN_STATUS_META: Record<string, RunStatusMeta> = {
  draft: { label: '草稿', color: 'default', tone: 'muted' },
  pending: { label: '待执行', color: 'gold', tone: 'processing' },
  queued: { label: '排队中', color: 'gold', tone: 'processing' },
  claimed: { label: '已领取', color: 'cyan', tone: 'processing' },
  running: { label: '执行中', color: 'cyan', tone: 'processing' },
  stopping: { label: '停止中', color: 'cyan', tone: 'processing' },
  waiting_review: { label: '待审核', color: 'gold', tone: 'processing' },
  success: { label: '成功', color: 'success', tone: 'success' },
  failed: { label: '失败', color: 'error', tone: 'error' },
  error: { label: '异常', color: 'volcano', tone: 'error' },
  canceled: { label: '已取消', color: 'default', tone: 'muted' },
  skipped: { label: '已跳过', color: 'default', tone: 'muted' },
}

export function normalizeRunStatus(status?: string) {
  return (status ?? '').toLowerCase() || 'unknown'
}

export function runStatusMeta(status?: string): RunStatusMeta & { value: string } {
  const value = normalizeRunStatus(status)
  // 没有状态（接口还没返回）显示 '-'；后端新增的未知状态原样透出，便于对照日志。
  const fallback: RunStatusMeta = { label: value === 'unknown' ? '-' : value, color: 'default', tone: 'muted' }
  return { ...(RUN_STATUS_META[value] ?? fallback), value }
}

export function isRunInProgress(status?: string) {
  return (RUN_ACTIVE_STATUSES as readonly string[]).includes(normalizeRunStatus(status))
}

export function isRunWorkerActive(status?: string) {
  return (RUN_WORKER_STATUSES as readonly string[]).includes(normalizeRunStatus(status))
}

export function isRunStoppable(status?: string) {
  return (RUN_STOPPABLE_STATUSES as readonly string[]).includes(normalizeRunStatus(status))
}

export function isRunPollingStatus(status?: string) {
  return (RUN_POLLING_STATUSES as readonly string[]).includes(normalizeRunStatus(status))
}
