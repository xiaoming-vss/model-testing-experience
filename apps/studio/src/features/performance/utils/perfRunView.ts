import type { PerfRunStatus, PerfSuiteRunItem, PerfSuiteRunItemStatus } from '../types'
import { PERF_STATUS_LABELS, perfMetricsFromSummary } from './perf'
import { PERF_LOAD_PROFILE_LABELS, type PerfLoadProfile } from './perfLoadModel'

export const PERF_ITEM_STATUS_LABELS: Record<PerfSuiteRunItemStatus, string> = {
  pending: '待执行',
  queued: '排队中',
  running: '运行中',
  completed: '已完成',
  failed: '失败',
  stopped: '已停止',
  canceled: '已取消',
  skipped: '已跳过',
}

export const PERF_STATUS_FILTER_OPTIONS = [
  { value: 'all', label: '全部状态' },
  ...Object.entries(PERF_STATUS_LABELS).map(([value, label]) => ({ value, label })),
]

export const perfTerminalLogClass =
  'max-h-[320px] overflow-auto rounded-md bg-[var(--srf-terminal-bg)] p-3.5 font-mono text-[11px] leading-6 text-[var(--srf-terminal-text)] whitespace-pre-wrap'

export const perfMetricGridClass = 'grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-6'

export const perfMetricCardClass =
  'rounded-[10px] border border-[var(--app-request-card-border)] bg-[var(--app-surface)] px-3 py-2'

export const perfMetricValueClass =
  'mt-0.5 font-mono text-base font-semibold leading-6 text-app-surface-text'

export const perfNoticeBoxClass =
  'rounded-lg border border-app-surface-border bg-app-surface-hover px-3 py-2 text-xs text-app-surface-text-muted'

export const perfHistoryFilterRowClass = 'flex flex-wrap items-center justify-between gap-2'
export const perfHistorySideActionsClass = 'flex items-center gap-2'
export const perfSectionStackSmClass = 'flex flex-col gap-2'
export const perfSectionStackClass = 'flex flex-col gap-3'
export const perfCardHeadingClass = 'mb-2 text-xs font-semibold text-app-surface-text'
export const perfLogActionsRowClass = 'flex justify-end'
export const perfDockMainClass = 'flex min-w-0 items-center gap-2'
export const perfDockTitleClass = 'font-semibold text-app-surface-text'
export const perfConsoleHeaderMainClass = 'flex min-w-0 flex-wrap items-center gap-2'
export const perfConsoleHeaderActionsClass = 'flex flex-wrap items-center gap-1.5'
export const perfConsoleFootMetaClass = 'flex flex-wrap items-center gap-3'
export const perfConsoleMetaStrongClass = 'font-mono font-semibold text-[var(--srf-text-secondary)]'

export function perfItemStatusColor(status: PerfSuiteRunItemStatus) {
  if (status === 'completed') return 'success'
  if (status === 'failed') return 'error'
  if (status === 'running' || status === 'queued') return 'processing'
  if (status === 'stopped' || status === 'canceled') return 'warning'
  return 'default'
}

export function resolvePerfStatusTone(status?: PerfRunStatus) {
  if (status === 'completed') return 'green'
  if (status === 'failed') return 'red'
  if (status === 'queued' || status === 'running' || status === 'stopping') return 'amber'
  return 'slate'
}

export function isPerfItemSettled(status: PerfSuiteRunItemStatus) {
  return status !== 'pending' && status !== 'queued' && status !== 'skipped'
}

function finiteNumber(value: unknown) {
  return typeof value === 'number' && Number.isFinite(value) ? value : null
}

export function formatPerfRunLoadLabel(load: Record<string, unknown> | null | undefined) {
  if (!load) return '-'
  const model = load.model
  if (model === 'vus') return `${finiteNumber(load.vus) ?? '-'} VUs · ${String(load.duration ?? '-')}`
  if (model === 'arrival_rate' || model === 'request_rate') {
    return `${finiteNumber(load.rate) ?? '-'} req/${String(load.timeUnit ?? 's')} · ${String(load.duration ?? '-')}`
  }
  if (model === 'staged_vus') {
    const profile: PerfLoadProfile =
      load.profile === 'step' || load.profile === 'spike' ? load.profile : 'custom'
    const stages = Array.isArray(load.stages) ? load.stages : []
    const peak = stages.reduce<number>((max, stage) => {
      const target = finiteNumber((stage as Record<string, unknown> | null)?.target)
      return target === null ? max : Math.max(max, target)
    }, 0)
    return `${PERF_LOAD_PROFILE_LABELS[profile]} · 峰值 ${peak} VUs`
  }
  return String(model ?? '-')
}

export type PerfSuiteAggregatedMetrics = {
  requests: number
  iterations: number
  rps: number
  p95: number | null
  p99: number | null
  failureRate: number | null
  finished: number
  total: number
  hasRemoteWriteError: boolean
}

export function aggregatePerfSuiteMetrics(items: PerfSuiteRunItem[]): PerfSuiteAggregatedMetrics {
  let requests = 0
  let iterations = 0
  let rps = 0
  let p95: number | null = null
  let p99: number | null = null
  let failedRequests = 0
  let finished = 0
  let hasRemoteWriteError = false

  for (const item of items) {
    if (item.flags?.includes('remote_write_error')) hasRemoteWriteError = true
    if (['completed', 'failed', 'canceled', 'stopped', 'skipped'].includes(item.status)) {
      finished += 1
    }
    const metric = perfMetricsFromSummary(item.summary)
    requests += metric.requests ?? 0
    iterations += metric.iterations ?? 0
    rps += metric.rps ?? 0
    if (metric.p95 !== null) p95 = p95 === null ? metric.p95 : Math.max(p95, metric.p95)
    if (metric.p99 !== null) p99 = p99 === null ? metric.p99 : Math.max(p99, metric.p99)
    failedRequests += (metric.failureRate ?? 0) * (metric.requests ?? 0)
  }

  return {
    requests,
    iterations,
    rps,
    p95,
    p99,
    failureRate: requests > 0 ? failedRequests / requests : null,
    finished,
    total: items.length,
    hasRemoteWriteError,
  }
}

export async function copyPerfLogText(text: string) {
  try {
    await navigator.clipboard.writeText(text)
    return true
  } catch {
    return false
  }
}
