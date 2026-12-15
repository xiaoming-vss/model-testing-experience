import { useEffect, useState } from 'react'
import { useParams } from 'react-router-dom'
import { ReloadOutlined } from '@ant-design/icons'
import { useQuery } from '@tanstack/react-query'
import { Alert, Button, Segmented, Select, Spin, Tag, theme } from 'antd'
import { api } from '@/services/api'
import { getErrorMessage } from '@/utils/format'
import type { PerfReport, PerfRun, ReportMetrics } from '../types'
import {
  PerfReportChart,
  reportSectionSub,
  reportSectionTitle,
  type ChartControl,
  type TimeRange,
} from '../components/PerfReportChart'
import { ReportTimePicker, type WindowSelection } from '../components/ReportTimePicker'
import { PerfReportFacts } from '../components/PerfReportFacts'
import { PerfReportSidebar } from '../components/PerfReportSidebar'
import { isPerfRunActive, metricNumber, perfMetricsFromSummary, stepTitle } from '../utils/perf'
import { perfHistoryFilterRowClass } from '../utils/perfRunView'

const notices: Record<string, string> = {
  unsupported_connection: '此接入未配置可信的 Prometheus 查询地址或认证方式不受支持',
  connection_changed: '原监控接入已变更或不可用',
  query_denied: '监控接入没有查询权限',
  insufficient_samples: '样点不足，部分曲线暂不可用',
  no_samples: '所选时间内未收到监控样点',
  query_timeout: '监控查询超时',
  archive_read_failed: '归档读取失败，已尝试在线查询',
  too_many_samples: '数据量过大，请缩短查询区间',
  incomplete_coverage: '归档覆盖不完整',
}

const archiveNames: Record<string, string> = {
  ready: '已归档',
  pending: '等待归档',
  building: '归档中',
  partial: '部分归档',
  failed: '归档失败',
  unavailable: '无归档',
}

function ReportAlerts({
  run,
  info,
  metricsError,
  warnings,
}: {
  run: PerfRun
  info: PerfReport
  metricsError: unknown
  warnings: string[]
}) {
  const warningText = warnings.map(w => notices[w] ?? '监控查询失败').join(' · ')
  return (
    <>
      {info.archiveStatus === 'failed' ? (
        <Alert type="warning" title={notices[info.archiveError] ?? '历史快照保存失败，当前尝试读取监控数据'} />
      ) : null}
      {run.errorMessage ? <Alert type="error" title={run.errorMessage} /> : null}
      {run.flags.includes('remote_write_error') ? (
        <Alert type="warning" title="监控写入异常，趋势可能不完整" />
      ) : null}
      {metricsError ? <Alert type="error" title={getErrorMessage(metricsError)} /> : null}
      {warningText ? <Alert type="warning" title={warningText} /> : null}
    </>
  )
}

function TrendSections({
  info,
  data,
  control,
  steps,
  setSteps,
  latency,
  setLatency,
}: {
  info: PerfReport
  data: ReportMetrics | undefined
  control: ChartControl
  steps: string[]
  setSteps: (s: string[]) => void
  latency: string
  setLatency: (v: string) => void
}) {
  const { token } = theme.useToken()
  const all = data?.series ?? []
  const palette = [
    token.cyan,
    token.orange,
    token.purple,
    token.green,
    token.magenta,
    token.blue,
    token.gold,
    token.red,
  ]
  const timeZone = Intl.DateTimeFormat().resolvedOptions().timeZone
  const latencyColor = latency === 'p99' ? token.colorWarning : token.green

  function chart(
    title: string,
    metric: string,
    semanticColor: string,
    options?: { interfaces?: boolean; unitFallback?: string; height?: number },
  ) {
    const interfaces = options?.interfaces ?? false
    const lines = all.filter(
      s => s.metric === metric && (interfaces && steps.length ? !!s.stepId : !s.stepId),
    )
    const multiCompare = interfaces && steps.length > 1
    return (
      <PerfReportChart
        title={title}
        control={control}
        unitFallback={options?.unitFallback}
        height={options?.height}
        lines={lines.map((s, index) => {
          const step = info.steps.find(v => v.stepId === s.stepId)
          const color = multiCompare
            ? palette[Math.max(0, steps.indexOf(step?.stepId ?? '')) % palette.length]
            : lines.length > 1
              ? palette[index % palette.length]
              : semanticColor
          return {
            ...s,
            label: step ? stepTitle(step) : s.scenario && s.scenario !== 'main' ? s.scenario : title,
            color,
          }
        })}
      />
    )
  }

  return (
    <>
      <section id="overview" className="flex scroll-mt-16 flex-col gap-2">
        <div className={perfHistoryFilterRowClass}>
          <h2 className={reportSectionTitle}>
            总览监控趋势 <span className={reportSectionSub}>全局吞吐 · 错误窗口 · 并发负载</span>
          </h2>
          <span className="text-xs text-[var(--srf-text-muted)]">{timeZone} · 拖选放大，双击复位</span>
        </div>
        <div className="grid gap-3 lg:grid-cols-3">
          {chart('请求吞吐量', 'qps', token.cyan, { unitFallback: 'req/s', height: 148 })}
          {chart(`HTTP 失败请求 / ${Math.max(5, data?.resolutionSec ?? 1)} 秒窗口`, 'failed', token.colorError, {
            unitFallback: '次',
            height: 148,
          })}
          {chart('活跃虚拟用户', 'vus', token.purple, { unitFallback: 'VU', height: 148 })}
        </div>
      </section>

      <section id="interfaces" className="flex scroll-mt-16 flex-col gap-2">
        <div className={perfHistoryFilterRowClass}>
          <h2 className={reportSectionTitle}>
            性能趋势{' '}
            <span className={reportSectionSub}>
              {steps.length ? `已选 ${steps.length} 个接口对比` : '用例汇总视角'}
            </span>
          </h2>
          <div className="flex shrink-0 flex-wrap items-center gap-2 sm:flex-nowrap">
            <Segmented
              aria-label="耗时统计"
              size="small"
              value={latency}
              onChange={v => setLatency(String(v))}
              options={['avg', 'p95', 'p99'].map(value => ({ value, label: value.toUpperCase() }))}
            />
            <Select
              mode="multiple"
              size="small"
              allowClear
              maxCount={8}
              maxTagCount="responsive"
              aria-label="接口筛选"
              className="w-full sm:w-72"
              showSearch={{ optionFilterProp: 'label' }}
              placeholder="用例汇总 · 选择接口对比"
              value={steps}
              onChange={setSteps}
              options={info.steps.map(s => ({
                value: s.stepId,
                label: `${stepTitle(s)} · ${s.method} ${s.pathTemplate}`,
              }))}
            />
          </div>
        </div>
        <div className="grid gap-3 lg:grid-cols-2">
          {chart('请求吞吐量', 'qps', token.cyan, { interfaces: true, unitFallback: 'req/s', height: 162 })}
          {chart(`响应时间 · ${latency.toUpperCase()}`, latency, latencyColor, {
            interfaces: true,
            unitFallback: 'ms',
            height: 162,
          })}
          {chart('步骤失败速率', 'stepFailures', token.orange, {
            interfaces: true,
            unitFallback: '次/s',
            height: 162,
          })}
          {chart('HTTP 失败率', 'failureRate', token.red, { interfaces: true, unitFallback: '%', height: 162 })}
        </div>
      </section>
    </>
  )
}

export function PerfReportPage() {
  const { runId = '' } = useParams()
  return <RunReport key={runId} runId={runId} />
}

function RunReport({ runId }: { runId: string }) {
  const [selection, setSelection] = useState<WindowSelection>(null)
  const [steps, setSteps] = useState<string[]>([])
  const [cursor, setCursor] = useState<number | null>(null)
  const [latency, setLatency] = useState('p95')
  const [activeSection, setActiveSection] = useState('overview')

  const detail = useQuery({
    queryKey: ['perfRun', runId],
    queryFn: () => api.getPerfRun(runId),
    retry: false,
    refetchOnWindowFocus: true,
    refetchInterval: q => (isPerfRunActive(q.state.data?.status) ? 5000 : false),
  })
  const run = detail.data
  const active = isPerfRunActive(run?.status)

  const report = useQuery({
    queryKey: ['perfReport', runId, run?.status],
    queryFn: ({ signal }) => api.getPerfReport(runId, signal),
    retry: false,
    refetchOnWindowFocus: true,
    enabled: !!run,
    refetchInterval: q =>
      active || ['pending', 'building'].includes(q.state.data?.archiveStatus ?? '') ? 5000 : false,
  })
  const info = report.data
  const first = info?.startedAt ? Date.parse(info.startedAt) : 0
  const last = info?.finishedAt
    ? Date.parse(info.finishedAt)
    : info?.asOf
      ? Date.parse(info.asOf)
      : report.dataUpdatedAt
  const rolling = typeof selection === 'number' ? selection : null

  const metrics = useQuery({
    queryKey: ['perfMetrics', runId, steps, selection, run?.status, info?.archiveStatus],
    enabled: !!first && last >= first,
    retry: false,
    refetchOnWindowFocus: true,
    refetchInterval: active && !Array.isArray(selection) ? 5000 : false,
    queryFn: ({ signal }) => {
      const params = new URLSearchParams()
      steps.forEach(s => params.append('stepId', s))
      if (Array.isArray(selection)) {
        params.set('from', new Date(selection[0]).toISOString())
        params.set('to', new Date(selection[1]).toISOString())
      } else if (rolling) {
        const end = info?.finishedAt ? last : Date.now()
        params.set('from', new Date(Math.max(first, end - rolling * 1000)).toISOString())
      }
      return api.getPerfMetrics(runId, params, signal)
    },
  })

  useEffect(() => {
    const old = document.title
    document.title = `${run?.caseName ?? '单用例'} · 性能报告`
    return () => {
      document.title = old
    }
  }, [run?.caseName])

  if (detail.error || report.error) {
    return <Alert type="error" title={getErrorMessage(detail.error ?? report.error)} />
  }
  if (!run || !info) return <Spin fullscreen />

  const data = metrics.data
  const range: TimeRange = data ? [data.from, data.to] : [first, last]
  const stats = perfMetricsFromSummary(run.summary)
  const requests = stats.requests ?? info.live?.requests ?? data?.totals.requests
  const failed = metricNumber(run.summary, 'http_req_failed', 'passes') ?? info.live?.failed ?? data?.totals.failed
  const rate = stats.failureRate ?? (requests && failed != null ? failed / requests : null)
  const outcome: '达标' | '未达标' | '未判定' = info.criteria.some(c => c.passed === false)
    ? '未达标'
    : info.criteria.length && info.criteria.every(c => c.passed)
      ? '达标'
      : '未判定'

  const sourceControls = data ? (
    <>
      <Tag color={data.source === 'archive' ? 'blue' : data.source === 'prometheus' ? 'cyan' : 'default'} className="m-0">
        {data.source === 'archive' ? '历史快照' : data.source === 'prometheus' ? 'Prometheus' : '趋势暂不可用'} ·{' '}
        {data.resolutionSec} 秒粒度
      </Tag>
      <Button size="small" icon={<ReloadOutlined />} loading={metrics.isFetching} onClick={() => void metrics.refetch()}>
        刷新图表
      </Button>
    </>
  ) : null

  return (
    <div className="tp-surface min-h-screen w-full bg-[var(--app-shell-bg)] text-[var(--srf-text)] xl:grid xl:grid-cols-[308px_minmax(0,1fr)]">
      <PerfReportSidebar
        run={run}
        info={info}
        active={active}
        archiveLabel={archiveNames[info.archiveStatus] ?? info.archiveStatus}
        outcome={outcome}
        first={first}
        last={last}
        requests={requests}
        failed={failed}
        rate={rate}
        qps={stats.rps ?? info.live?.qps ?? null}
        avg={metricNumber(run.summary, 'http_req_duration', 'avg') ?? info.live?.avg ?? null}
        p95={stats.p95 ?? info.live?.p95 ?? null}
        p99={stats.p99 ?? info.live?.p99 ?? null}
        activeSection={activeSection}
        onSelectSection={setActiveSection}
      />

      <main className="flex min-w-0 flex-col">
        {first > 0 || sourceControls ? (
          <div className="sticky top-0 z-20 border-b border-[var(--srf-card-border)] bg-[var(--srf-card)] px-4 py-2.5">
            {first > 0 ? (
              <ReportTimePicker
                key={JSON.stringify(selection)}
                selection={selection}
                range={range}
                bounds={[first, last]}
                onChange={setSelection}
                rightSlot={sourceControls}
              />
            ) : (
              <div className="flex flex-wrap items-center justify-end gap-2 text-xs">{sourceControls}</div>
            )}
          </div>
        ) : null}

        <div className="flex min-w-0 flex-col gap-3.5 p-4">
          <ReportAlerts run={run} info={info} metricsError={metrics.error} warnings={data?.warnings ?? []} />
          <TrendSections
            info={info}
            data={data}
            control={{ range, cursor, setCursor, zoom: setSelection }}
            steps={steps}
            setSteps={setSteps}
            latency={latency}
            setLatency={setLatency}
          />
          <PerfReportFacts
            run={run}
            info={info}
            outcome={outcome}
            selectedSteps={steps}
            select={id => setSteps([id])}
            onClearSteps={() => setSteps([])}
          />
        </div>
      </main>
    </div>
  )
}
