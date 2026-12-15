import type { ReportStep, PerfRunOutcome, PerfRunStatus } from '../types'
import { formatBytes } from '@/shared/utils/value'

export const PERF_STATUS_LABELS: Record<PerfRunStatus, string> = {
  queued: '排队中',
  running: '运行中',
  stopping: '正在停止',
  completed: '已完成',
  failed: '失败',
  stopped: '已停止',
  canceled: '已取消',
}

export const PERF_OUTCOME_LABELS: Record<PerfRunOutcome, string> = {
  passed: '达标',
  threshold_failed: '阈值未达标',
  inconclusive: '未判定',
  execution_error: '执行异常',
  stopped: '已停止',
}

export function workerOutcomeLabel(outcome: PerfRunOutcome) {
  if (outcome === 'passed') return 'k6 阈值通过'
  if (outcome === 'threshold_failed') return 'k6 阈值未通过'
  return PERF_OUTCOME_LABELS[outcome]
}

export function isPerfRunActive(status: PerfRunStatus | undefined) {
  return status === 'queued' || status === 'running' || status === 'stopping'
}

export function buildDefaultPerfYaml(name: string) {
  return `specVersion: "1.0"
case:
  name: ${JSON.stringify(name.trim() || '新的性能用例')}
  steps:
    - name: request
      method: GET
      path: /
      checks:
        - type: status
          op: eq
          value: 200
  load:
    model: vus
    vus: 1
    duration: "10s"
  acceptance:
    source: missing
`
}

export type PerfMetricSummary = {
  rps: number | null
  p95: number | null
  p99: number | null
  failureRate: number | null
  vus: number | null
  requests: number | null
  iterations: number | null
}

function metricValues(summary: Record<string, unknown> | null | undefined, name: string) {
  const metrics = summary?.metrics
  if (!metrics || typeof metrics !== 'object') return null
  const metric = (metrics as Record<string, unknown>)[name]
  if (!metric || typeof metric !== 'object') return null
  const values = (metric as Record<string, unknown>).values
  return values && typeof values === 'object' ? values as Record<string, unknown> : null
}

export function metricNumber(summary: Record<string, unknown> | null | undefined, name: string, key: string) {
  const value = metricValues(summary, name)?.[key]
  return typeof value === 'number' && Number.isFinite(value) ? value : null
}

export function perfMetricsFromSummary(
  summary: Record<string, unknown> | null | undefined,
): PerfMetricSummary {
  return {
    rps: metricNumber(summary, 'http_reqs', 'rate'),
    p95: metricNumber(summary, 'http_req_duration', 'p(95)') ?? metricNumber(summary, 'http_req_duration', 'p95'),
    p99: metricNumber(summary, 'http_req_duration', 'p(99)') ?? metricNumber(summary, 'http_req_duration', 'p99'),
    failureRate: metricNumber(summary, 'http_req_failed', 'rate'),
    vus: metricNumber(summary, 'vus', 'value') ?? metricNumber(summary, 'vus', 'max'),
    requests: metricNumber(summary, 'http_reqs', 'count'),
    iterations: metricNumber(summary, 'iterations', 'count'),
  }
}

export function formatPerfMetric(value: number | null, digits = 1, suffix = '') {
  if (value === null) return '-'
  return `${value.toFixed(digits)}${suffix}`
}

export function formatPerfPercent(value: number | null) {
  if (value === null) return '-'
  return `${(value * 100).toFixed(2)}%`
}

export function formatPerfFileSize(size: number) {
  return formatBytes(size, 1)
}

export function formatPerfDuration(durationMs: number) {
  if (!Number.isFinite(durationMs) || durationMs <= 0) return '-'
  const seconds = Math.round(durationMs / 1000)
  if (seconds < 60) return `${seconds} 秒`
  const minutes = Math.floor(seconds / 60)
  const remainder = seconds % 60
  return `${minutes} 分 ${remainder} 秒`
}

export function perfStatusColor(status: PerfRunStatus | undefined) {
  if (status === 'running' || status === 'queued') return 'processing'
  if (status === 'stopping') return 'warning'
  if (status === 'completed') return 'success'
  if (status === 'failed') return 'error'
  return 'default'
}

export function perfOutcomeColor(outcome: PerfRunOutcome | '' | undefined) {
  if (outcome === 'passed') return 'success'
  if (outcome === 'threshold_failed') return 'warning'
  if (outcome === 'execution_error') return 'error'
  return 'default'
}

export function performanceChains(summary: Record<string, unknown> | null | undefined) {
  const metrics = summary?.metrics
  if (!metrics || typeof metrics !== 'object') return []
  const ids = new Set(Object.keys(metrics).flatMap(key => {
    const match = /^mtx_(?:planned|started)\{scenario:([\w-]+)\}$/.exec(key)
    return match ? [match[1]] : []
  }))
  const chains = Array.from(ids).map(id => {
    const metric = (name: string, field = 'count') => metricNumber(summary, name+'{scenario:'+id+'}', field)
    return { id, planned: metric('mtx_planned'), started: metric('mtx_started'), succeeded: metric('mtx_succeeded'), failed: metric('mtx_failed'),
      dropped: metric('dropped_iterations'), p95: metric('mtx_business_duration', 'p(95)') }
  })
  const total = chains.reduce((sum,c) => sum + (c.started ?? 0),0)
  return chains.map(c => ({...c, share: total && c.started !== null ? c.started/total : null}))
}

export function reportPath(runId: string) {
  return `/performance/runs/${encodeURIComponent(runId)}/report`
}

export function stepTitle(step: ReportStep) {
  return [step.scenario === 'main' ? '' : step.scenario, step.name].filter(Boolean).join(' / ')
}
