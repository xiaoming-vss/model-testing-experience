import { useQuery } from '@tanstack/react-query'
import { api } from '@/services/api'
import { PERF_RUN_POLL_INTERVAL } from '@/domain/runs/polling'
import {
  DownOutlined,
  HistoryOutlined,
  ReloadOutlined,
  StopOutlined,
} from '@ant-design/icons'
import { Alert, Button, Empty } from 'antd'
import { formatTime, getErrorMessage } from '@/utils/format'
import type { PerfRun } from '../types'
import {
  reportPath,
  workerOutcomeLabel,
  PERF_STATUS_LABELS,
  formatPerfDuration,
  formatPerfMetric,
  formatPerfPercent,
  isPerfRunActive,
  perfMetricsFromSummary,
} from '../utils/perf'
import {
  perfConsoleFootMetaClass,
  perfConsoleHeaderActionsClass,
  perfConsoleHeaderMainClass,
  perfConsoleMetaStrongClass,
  resolvePerfStatusTone,
} from '../utils/perfRunView'
import { PerfCaseRunDetailContent, type PerfCaseRunTab } from './PerfCaseRunDetailContent'

type Props = {
  run: PerfRun | null
  loading: boolean
  error: Error | null
  refreshing: boolean
  stopping: boolean
  canStop: boolean
  totalHistoryCount: number
  isViewingHistory: boolean
  tab: PerfCaseRunTab
  onTabChange: (tab: PerfCaseRunTab) => void
  onBackToLatest: () => void
  onOpenHistory: () => void
  onRefresh: () => void
  onStop: () => void
  onCollapse: () => void
}

function useConsoleOverview(run: PerfRun | null) {
  const runId = run?.runId ?? ''
  const polling = run?.status === 'running' || run?.status === 'stopping'
  const report = useQuery({
    queryKey: ['perfReport', runId, run?.status],
    queryFn: ({ signal }) => api.getPerfReport(runId, signal),
    enabled: polling,
    retry: false,
    refetchOnWindowFocus: true,
    refetchInterval: polling ? PERF_RUN_POLL_INTERVAL : false,
  })
  const sample = polling ? report.data : undefined
  const live = sample?.live
  const metrics = perfMetricsFromSummary(run?.summary)
  if (live) {
    metrics.requests = live.requests ?? null
    metrics.iterations = live.iterations ?? null
    metrics.rps = live.qps ?? null
    metrics.p95 = live.p95 ?? null
    metrics.p99 = live.p99 ?? null
    metrics.failureRate = live.requests && live.failed != null ? live.failed / live.requests : null
  }
  const durationMs = sample?.startedAt && sample.asOf
    ? Date.parse(sample.asOf) - Date.parse(sample.startedAt)
    : run?.durationMs ?? 0
  const unavailable = polling && (report.isError || Boolean(sample?.liveError))
  const liveMessage = run?.status === 'queued' ? '排队中，等待执行。'
    : unavailable ? '实时指标暂不可用，正在重试。执行状态仍会刷新。'
    : live?.requests == null ? '等待 Prometheus 返回首批请求指标。'
    : `Prometheus · 每 3 秒刷新 · 上次查询 ${formatTime(sample?.asOf ?? '')} · 最终数据以 k6 摘要为准。`
  return {
    report, polling,
    overview: { metrics, durationMs, liveMessage: isPerfRunActive(run?.status) ? liveMessage : '', unavailable },
  }
}

export function PerfCaseRunConsole({
  run,
  loading,
  error,
  refreshing,
  stopping,
  canStop,
  totalHistoryCount,
  isViewingHistory,
  tab,
  onTabChange,
  onBackToLatest,
  onOpenHistory,
  onRefresh,
  onStop,
  onCollapse,
}: Props) {
  const active = isPerfRunActive(run?.status)
  const tone = resolvePerfStatusTone(run?.status)
  const { report, polling, overview } = useConsoleOverview(run)
  const { metrics, durationMs } = overview
  const outcomeLabel = run?.outcome ? workerOutcomeLabel(run.outcome) : '未判定'

  const tabs: Array<{ value: PerfCaseRunTab; label: string; count?: number }> = [
    { value: 'overview', label: '执行概览' },
    { value: 'logs', label: 'k6 日志' },
    { value: 'snapshot', label: '数据与快照', count: run?.dataFiles?.length ?? 0 },
  ]

  return (
    <div className="flex h-full flex-col overflow-hidden bg-[var(--srf-hover)]" data-tab-motion-scope>
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--srf-divider)] bg-[var(--srf-card)] px-4 py-2">
        <div className={perfConsoleHeaderMainClass}>
          <span className="text-[12px] font-bold text-[var(--srf-text)]">单用例运行结果</span>
          {run ? (
            <>
              <span className={`inline-flex items-center gap-1.5 rounded-full border border-[var(--srf-tone-border)] bg-[var(--srf-tone-bg)] px-2 py-0.5 text-[11px] font-semibold leading-4 text-[var(--srf-tone-text)] tone-${tone}`}>
                <span className="h-1.5 w-1.5 rounded-full bg-current" aria-hidden="true" />
                {PERF_STATUS_LABELS[run.status]}
              </span>
              <span className="rounded-full border border-[var(--srf-tone-border)] bg-[var(--srf-tone-bg)] px-2 py-0.5 text-[11px] font-semibold leading-4 text-[var(--srf-tone-text)] tone-slate">
                {outcomeLabel}
              </span>
              {isViewingHistory ? (
                <span className="inline-flex items-center gap-1.5 rounded-full border border-[var(--srf-tone-border)] bg-[var(--srf-tone-bg)] px-2 py-0.5 text-[11px] text-[var(--srf-tone-text)] tone-amber">
                  查看历史记录
                  <button
                    type="button"
                    className="cursor-pointer border-0 bg-transparent p-0 text-[11px] font-semibold text-inherit underline"
                    onClick={onBackToLatest}
                  >
                    回到最新
                  </button>
                </span>
              ) : null}
              <span className="flex flex-wrap items-center gap-2.5 text-[11px] text-[var(--srf-text-muted)]">
                <span>耗时 <strong className={perfConsoleMetaStrongClass}>{formatPerfDuration(durationMs)}</strong></span>
                <span>RPS <strong className={perfConsoleMetaStrongClass}>{formatPerfMetric(metrics.rps, 1)}</strong></span>
                <span>P95 <strong className={perfConsoleMetaStrongClass}>{formatPerfMetric(metrics.p95, 1, ' ms')}</strong></span>
                <span>失败率 <strong className={perfConsoleMetaStrongClass}>{formatPerfPercent(metrics.failureRate)}</strong></span>
                <span>环境 <strong className="font-semibold text-[var(--srf-text-secondary)]">{run.environmentName || '-'}</strong></span>
              </span>
            </>
          ) : null}
        </div>

        <div className={perfConsoleHeaderActionsClass}>
          <Button size="small" icon={<HistoryOutlined />} onClick={onOpenHistory}>
            历史记录{totalHistoryCount > 0 ? ` (${totalHistoryCount})` : ''}
          </Button>
          {run ? (
            <>
              <Button size="small" icon={<ReloadOutlined />} loading={refreshing || report.isFetching} onClick={() => {
                onRefresh()
                if (polling) void report.refetch()
              }}>
                刷新
              </Button>
              <Button size="small" type="primary" aria-label="查看报告（新标签页）" href={reportPath(run.runId)} target="_blank" rel="noopener">
                查看报告 ↗
              </Button>
            </>
          ) : null}
          {run && canStop && active ? (
            <Button
              size="small"
              danger
              icon={<StopOutlined />}
              loading={stopping}
              disabled={run.status === 'stopping'}
              onClick={onStop}
            >
              {run.status === 'stopping' ? '正在停止' : '停止运行'}
            </Button>
          ) : null}
          <Button size="small" type="text" icon={<DownOutlined />} aria-label="收起单用例控制台" onClick={onCollapse}>
            收起
          </Button>
        </div>
      </div>

      {run ? (
        <div className="flex flex-wrap items-center gap-4 border-b border-[var(--srf-divider)] bg-[var(--srf-card)] px-4" role="tablist">
          {tabs.map((item) => (
            <button
              key={item.value}
              type="button"
              role="tab"
              aria-selected={tab === item.value}
              className={`inline-flex cursor-pointer items-center gap-1.5 border-0 border-b-2 bg-transparent py-2 text-[12px] transition-colors hover:text-[var(--srf-text)] ${tab === item.value ? 'border-b-[var(--srf-accent)] font-semibold text-[var(--srf-accent)]' : 'border-b-transparent text-[var(--srf-text-secondary)]'}`}
              onClick={() => onTabChange(item.value)}
            >
              {item.label}
              {item.count ? (
                <span className="rounded-full bg-[var(--srf-chip)] px-[5px] font-mono text-[10px] leading-4 text-[var(--srf-text-secondary)]">
                  {item.count}
                </span>
              ) : null}
            </button>
          ))}
        </div>
      ) : null}

      <div className="min-h-0 flex-1 overflow-auto px-4 py-3">
        {error && !run ? (
          <Alert showIcon type="error" title={getErrorMessage(error)} />
        ) : loading && !run ? (
          <Empty description="单用例运行详情加载中..." image={Empty.PRESENTED_IMAGE_SIMPLE} />
        ) : run ? (
          <PerfCaseRunDetailContent run={run} tab={tab}
            overview={overview} />
        ) : (
          <Empty description="暂无单用例运行记录" image={Empty.PRESENTED_IMAGE_SIMPLE} />
        )}
      </div>

      {run ? (
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[var(--srf-divider)] bg-[var(--srf-card)] px-4 py-1.5 text-[11px] text-[var(--srf-text-muted)]">
          <div className={perfConsoleFootMetaClass}>
            <span className="font-mono">{run.runId}</span>
            <span>用例版本 v{run.caseVersion}</span>
            <span>监控：{run.monitoringConnectionName || '-'}</span>
            <span>开始：{formatTime(run.startedAt ?? run.createdAt)}</span>
            {run.finishedAt ? <span>结束：{formatTime(run.finishedAt)}</span> : null}
          </div>
          <span>单用例运行 · 手动</span>
        </div>
      ) : null}
    </div>
  )
}
