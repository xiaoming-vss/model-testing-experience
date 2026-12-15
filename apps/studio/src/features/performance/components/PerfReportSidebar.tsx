import { CheckOutlined, CopyOutlined, ExclamationOutlined } from '@ant-design/icons'
import { Progress, Tag, theme } from 'antd'
import { message } from '@/shared/utils/feedback'
import type { PerfReport, PerfRun } from '../types'
import {
  PERF_STATUS_LABELS,
  formatPerfDuration,
  formatPerfMetric,
  formatPerfPercent,
  perfStatusColor,
} from '../utils/perf'
import { copyPerfLogText, perfConsoleHeaderActionsClass } from '../utils/perfRunView'
import { reportMutedMicro } from './PerfReportChart'
import styles from '../styles/perf-report.module.css'

const formatDateTime = (stamp: number) => new Date(stamp).toLocaleString('zh-CN', { hour12: false })
const kpiTileClass =
  'rounded-[10px] border border-[var(--srf-divider)] bg-[var(--srf-card-meta-bg)] px-2.5 py-2'
const kpiValClass = 'mt-0.5 text-[17px] leading-snug font-bold tabular-nums text-[var(--srf-text)]'
const sidebarNavClass = 'flex flex-col gap-0.5'

export type PerfReportSidebarProps = {
  run: PerfRun
  info: PerfReport
  active: boolean
  archiveLabel: string
  outcome: '达标' | '未达标' | '未判定'
  first: number
  last: number
  requests: number | null | undefined
  failed: number | null | undefined
  rate: number | null
  qps: number | null
  avg: number | null
  p95: number | null
  p99: number | null
  activeSection: string
  onSelectSection: (sectionId: string) => void
}

function SidebarKpiMatrix({
  requests,
  failed,
  rate,
  qps,
  avg,
  p95,
  p99,
}: Pick<PerfReportSidebarProps, 'requests' | 'failed' | 'rate' | 'qps' | 'avg' | 'p95' | 'p99'>) {
  const { token } = theme.useToken()
  const hasFailures = (failed ?? 0) > 0 || (rate ?? 0) > 0

  const tiles: { label: string; text: string; color?: string }[] = [
    { label: '总请求数', text: requests?.toLocaleString('zh-CN') ?? '—', color: token.colorWarning },
    {
      label: 'HTTP 失败请求数',
      text: failed?.toLocaleString('zh-CN') ?? '—',
      color: (failed ?? 0) > 0 ? token.colorError : undefined,
    },
    { label: '平均 QPS · 全程', text: formatPerfMetric(qps, 2) },
    { label: '平均耗时 · 全程', text: formatPerfMetric(avg, 2, ' ms') },
    { label: 'P95 · 全程', text: formatPerfMetric(p95, 2, ' ms') },
    { label: 'P99 · 全程', text: formatPerfMetric(p99, 2, ' ms') },
  ]

  return (
    <div className="grid grid-cols-2 gap-2">
      <div className={`${kpiTileClass} col-span-2 flex items-center justify-between gap-2.5 px-3 py-2.5`}>
        <div className="min-w-0">
          <div className={reportMutedMicro}>HTTP 失败率 · 全程</div>
          <div
            className="mt-0.5 text-xl leading-tight font-bold tabular-nums"
            style={{ color: hasFailures ? token.colorError : token.colorSuccess }}
          >
            {formatPerfPercent(rate)}
          </div>
          <div className="mt-0.5 text-[11px] tabular-nums text-[var(--srf-text-muted)]">
            失败 {failed?.toLocaleString('zh-CN') ?? '—'} / 总请求 {requests?.toLocaleString('zh-CN') ?? '—'}
          </div>
        </div>
        <Progress
          type="dashboard"
          size={50}
          strokeWidth={9}
          percent={Math.min(100, Math.max(0, (rate ?? 0) * 100))}
          strokeColor={hasFailures ? token.colorError : token.colorSuccess}
          format={() =>
            hasFailures ? (
              <ExclamationOutlined style={{ color: token.colorError, fontSize: 13 }} />
            ) : (
              <CheckOutlined style={{ color: token.colorSuccess, fontSize: 13 }} />
            )
          }
        />
      </div>

      {tiles.map(tile => (
        <div key={tile.label} className={kpiTileClass}>
          <div className={reportMutedMicro}>{tile.label}</div>
          <div className={kpiValClass} style={tile.color ? { color: tile.color } : undefined}>
            {tile.text}
          </div>
        </div>
      ))}
    </div>
  )
}

export function PerfReportSidebar(props: PerfReportSidebarProps) {
  const { run, info, active, archiveLabel, outcome, first, last, activeSection, onSelectSection } = props

  async function handleCopyRunId() {
    const ok = await copyPerfLogText(run.runId)
    if (ok) message.success('运行 ID 已复制')
  }

  const navItems = [
    { id: 'overview', label: '总览监控趋势', count: '3 图' },
    { id: 'interfaces', label: '接口性能趋势', count: '4 图' },
    { id: 'details', label: '接口明细与验收标准', count: `${info.steps.length} 步骤` },
    { id: 'raw-archive', label: '运行配置与 k6 日志', count: '原始档案' },
  ]

  const metaRows: [string, string, string?][] = [
    ['项目 ID', run.projectId.length > 16 ? `${run.projectId.slice(0, 14)}…` : run.projectId, run.projectId],
    ['所属迭代', run.sprintName || '未关联迭代'],
    ['执行环境', run.environmentName || '—'],
    ['负载模型', info.load || '—'],
    ['开始时间', first ? formatDateTime(first) : '尚未开始'],
    ['结束时间', info.finishedAt ? formatDateTime(last) : '—'],
    ['持续时长', first ? formatPerfDuration(last - first) : '—'],
    ['监控接入', run.monitoringConnectionName || '—'],
    ...(info.asOf ? ([['查询于', formatDateTime(Date.parse(info.asOf))]] as [string, string][]) : []),
  ]

  return (
    <aside className="flex w-full shrink-0 flex-col gap-3 border-b border-[var(--srf-card-border)] bg-[var(--srf-card)] p-3.5 xl:sticky xl:top-0 xl:h-screen xl:w-[308px] xl:overflow-y-auto xl:border-r xl:border-b-0">
      <div className="flex flex-col gap-2 border-b border-[var(--srf-divider)] pb-3">
        <div className={perfConsoleHeaderActionsClass}>
          <Tag color={perfStatusColor(run.status)} className="m-0">
            {PERF_STATUS_LABELS[run.status]}
          </Tag>
          <Tag color={outcome === '未达标' ? 'red' : outcome === '达标' ? 'green' : 'default'} className="m-0">
            {outcome}
          </Tag>
          <Tag className="m-0">{active ? '每 5 秒刷新' : archiveLabel}</Tag>
        </div>
        <h1 className="m-0 text-[15.5px] leading-snug font-semibold text-[var(--srf-text)]">
          {run.caseName} <span className="font-medium text-[var(--srf-text-muted)]">· v{run.caseVersion}</span>
        </h1>
        <button
          type="button"
          className={`${styles.runIdButton} flex w-full cursor-pointer items-center justify-between gap-2 rounded-md px-2 py-1 text-left font-mono text-[11px]`}
          onClick={() => void handleCopyRunId()}
          title={`点击复制运行 ID：${run.runId}`}
        >
          <span className="truncate">{run.runId}</span>
          <CopyOutlined className="shrink-0" />
        </button>
      </div>

      <SidebarKpiMatrix
        requests={props.requests}
        failed={props.failed}
        rate={props.rate}
        qps={props.qps}
        avg={props.avg}
        p95={props.p95}
        p99={props.p99}
      />

      <dl className="m-0 flex flex-col gap-1.5 border-y border-[var(--srf-divider)] py-2.5 text-xs">
        {metaRows.map(([label, val, full]) => (
          <div key={label} className="flex items-baseline justify-between gap-2.5">
            <dt className="shrink-0 text-[11.5px] text-[var(--srf-text-muted)]">{label}</dt>
            <dd
              className={`m-0 min-w-0 truncate text-right font-medium text-[var(--srf-text)] tabular-nums ${
                label === '项目 ID' ? 'font-mono text-[11.5px]' : ''
              }`}
              title={full ?? val}
            >
              {val}
            </dd>
          </div>
        ))}
      </dl>

      <nav aria-label="报告目录" className={sidebarNavClass}>
        <div className="px-2 pb-1 text-[11px] font-semibold tracking-wide text-[var(--srf-text-muted)]">
          报告导航
        </div>
        {navItems.map(item => (
          <a
            key={item.id}
            href={`#${item.id}`}
            onClick={() => onSelectSection(item.id)}
            className={`${styles.navLink} ${
              activeSection === item.id ? styles.navLinkActive : ''
            } flex items-center justify-between rounded-md px-2.5 py-1.5 text-xs no-underline`}
          >
            <span>{item.label}</span>
            <span className={reportMutedMicro}>{item.count}</span>
          </a>
        ))}
      </nav>
    </aside>
  )
}
