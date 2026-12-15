import { useState } from 'react'
import { Button, Table, Tag, theme } from 'antd'
import type { PerfReport, PerfRun, ReportStep } from '../types'
import { formatPerfMetric, formatPerfPercent, performanceChains, stepTitle } from '../utils/perf'
import { ChainResults, PerfCaseRunDetailContent } from './PerfCaseRunDetailContent'
import { reportPanel, reportSectionSub, reportSectionTitle } from './PerfReportChart'
import styles from '../styles/perf-report.module.css'

type RawTab = 'snapshot' | 'logs' | 'both'
type Outcome = '达标' | '未达标' | '未判定'

function StepDetailsCard({
  steps,
  selectedSteps,
  select,
  onClearSteps,
}: {
  steps: ReportStep[]
  selectedSteps: string[]
  select: (id: string) => void
  onClearSteps: () => void
}) {
  const { token } = theme.useToken()
  return (
    <div className={`${reportPanel} flex flex-col`}>
      <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
        <h2 className={reportSectionTitle}>
          接口明细 · 全程 <span className={reportSectionSub}>共 {steps.length} 个步骤</span>
        </h2>
        {selectedSteps.length > 0 ? (
          <Button size="small" onClick={onClearSteps}>
            恢复用例汇总
          </Button>
        ) : null}
      </div>
      <Table<ReportStep>
        size="small"
        pagination={false}
        dataSource={steps}
        rowKey="stepId"
        scroll={{ x: 760 }}
        columns={[
          {
            title: '请求步骤',
            render: (_, step) => (
              <div className="min-w-0">
                <button
                  type="button"
                  className="cursor-pointer border-0 bg-transparent p-0 text-left font-medium text-[var(--app-list-name)] hover:underline"
                  onClick={() => {
                    select(step.stepId)
                    document.getElementById('interfaces')?.scrollIntoView?.({ behavior: 'smooth' })
                  }}
                >
                  {stepTitle(step)}
                </button>
                <div className="mt-0.5 flex max-w-72 items-center gap-1.5 truncate text-xs text-app-surface-text-muted">
                  <span className="shrink-0 rounded bg-[var(--srf-chip)] px-1 py-0.5 font-mono text-[10.5px] leading-none font-semibold text-[var(--srf-chip-text)]">
                    {step.method}
                  </span>
                  <span className="truncate font-mono text-[11.5px]">{step.pathTemplate}</span>
                </div>
              </div>
            ),
          },
          ...Object.entries({
            requests: '请求数',
            qps: '平均 QPS',
            avg: '平均耗时',
            p95: 'P95',
            p99: 'P99',
            failureRate: 'HTTP 失败率',
          }).map(([key, title]) => ({
            title,
            align: 'right' as const,
            render: (_: unknown, step: ReportStep) => {
              if (key === 'failureRate') {
                const val = step.values[key] ?? null
                return (
                  <span
                    className="tabular-nums"
                    style={{ color: (val ?? 0) > 0 ? token.colorError : token.colorSuccess }}
                  >
                    {formatPerfPercent(val)}
                  </span>
                )
              }
              return (
                <span className="tabular-nums">
                  {formatPerfMetric(
                    step.values[key] ?? null,
                    key === 'requests' ? 0 : 2,
                    ['avg', 'p95', 'p99'].includes(key) ? ' ms' : '',
                  )}
                </span>
              )
            },
          })),
          {
            title: '步骤失败原因',
            render: (_, step) => {
              const reasons = Object.entries({ request: '请求', check: '断言', extract: '提取' })
                .filter(([key]) => step.values[key])
                .map(([key, label]) => `${label} × ${step.values[key]}`)
                .join('、')
              return (
                <span style={{ color: reasons ? token.colorWarning : 'var(--srf-text-muted)' }}>
                  {reasons || '—'}
                </span>
              )
            },
          },
        ]}
      />
      <div className="mt-2.5 text-xs text-app-surface-text-muted">
        全程明细来自执行结束后的 k6 摘要。点击步骤名称可在「性能趋势」中聚焦对比；未采集的指标显示为 —。
      </div>
    </div>
  )
}

function CriteriaCard({ info, outcome }: { info: PerfReport; outcome: Outcome }) {
  return (
    <div className={`${reportPanel} flex flex-col`}>
      <div className="mb-2.5 flex items-center justify-between gap-2">
        <h2 className={reportSectionTitle}>用例验收标准</h2>
        <Tag color={outcome === '未达标' ? 'red' : outcome === '达标' ? 'green' : 'default'} className="m-0">
          {outcome}
        </Tag>
      </div>
      <div className={`flex flex-1 flex-col ${info.criteria.length ? 'justify-start' : 'justify-center'}`}>
        {info.criteria.length ? (
          <Table
            size="small"
            pagination={false}
            dataSource={info.criteria}
            rowKey={row => row.metric + row.expression}
            columns={[
              {
                title: '指标',
                dataIndex: 'metric',
                render: (v: string) => <span className="font-mono text-xs">{v}</span>,
              },
              {
                title: '目标',
                dataIndex: 'expression',
                render: (v: string) => <span className="font-mono text-xs text-[var(--srf-text-secondary)]">{v}</span>,
              },
              {
                title: '实际值',
                align: 'right',
                render: (_, item) => (
                  <span className="font-medium tabular-nums">
                    {item.actual == null
                      ? '—'
                      : item.expression.startsWith('rate') && item.metric === 'http_req_failed'
                        ? formatPerfPercent(item.actual)
                        : formatPerfMetric(item.actual, 3, item.metric.includes('duration') ? ' ms' : '')}
                  </span>
                ),
              },
              {
                title: '结果',
                align: 'right',
                render: (_, item) =>
                  item.passed == null ? (
                    <Tag className="m-0">未判定</Tag>
                  ) : (
                    <Tag color={item.passed ? 'green' : 'red'} className="m-0">
                      {item.passed ? '达标' : '未达标'}
                    </Tag>
                  ),
              },
            ]}
          />
        ) : (
          <div className="rounded-lg border border-dashed border-[var(--srf-card-border)] bg-[var(--srf-card-meta-bg)] px-3 py-5 text-center text-xs text-app-surface-text-muted">
            未设置验收标准
          </div>
        )}
        {!info.confirmed && info.criteria.length > 0 ? (
          <p className="mt-2 mb-0 text-xs text-app-surface-text-muted">验收标准未经用户确认，暂不判定。</p>
        ) : null}
      </div>
    </div>
  )
}

function RawArchivePanel({ run }: { run: PerfRun }) {
  const [rawTab, setRawTab] = useState<RawTab>('snapshot')
  return (
    <section
      id="raw-archive"
      className="min-w-0 scroll-mt-16 overflow-hidden rounded-xl border border-[var(--srf-card-border)] bg-[var(--srf-card)]"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--srf-card-border)] bg-[var(--srf-card-meta-bg)] px-3.5">
        <div className="flex items-center gap-1" role="tablist" aria-label="运行原始档案">
          {(
            [
              ['snapshot', '运行配置与快照'],
              ['logs', 'k6 日志'],
              ['both', '并排查看'],
            ] as const
          ).map(([key, label]) => (
            <button
              key={key}
              type="button"
              role="tab"
              aria-selected={rawTab === key}
              onClick={() => setRawTab(key)}
              className={`${styles.rawTab} ${
                rawTab === key ? styles.rawTabActive : ''
              } cursor-pointer border-0 bg-transparent px-3 py-2.5 text-xs`}
            >
              {label}
            </button>
          ))}
        </div>
        {run.k6Version || run.templateVersion ? (
          <span className="font-mono text-[11.5px] text-[var(--srf-text-muted)]">
            {[run.k6Version, run.templateVersion].filter(Boolean).join(' · ')}
          </span>
        ) : null}
      </div>
      <div className="p-3.5">
        {rawTab === 'snapshot' ? <PerfCaseRunDetailContent run={run} tab="snapshot" /> : null}
        {rawTab === 'logs' ? <PerfCaseRunDetailContent run={run} tab="logs" /> : null}
        {rawTab === 'both' ? (
          <div className="grid items-start gap-3 lg:grid-cols-2">
            <PerfCaseRunDetailContent run={run} tab="snapshot" />
            <div className="rounded-[10px] border border-[var(--srf-card-border)] bg-[var(--srf-card-meta-bg)] p-3">
              <PerfCaseRunDetailContent run={run} tab="logs" />
            </div>
          </div>
        ) : null}
      </div>
    </section>
  )
}

export function PerfReportFacts({
  run,
  info,
  outcome,
  selectedSteps,
  select,
  onClearSteps,
}: {
  run: PerfRun
  info: PerfReport
  outcome: Outcome
  selectedSteps: string[]
  select: (id: string) => void
  onClearSteps: () => void
}) {
  const chains = performanceChains(run.summary)
  return (
    <>
      <section id="details" className="flex scroll-mt-16 flex-col gap-3">
        {chains.length > 0 ? (
          <div className={reportPanel}>
            <div className="mb-2.5 flex items-center justify-between gap-2">
              <h2 className={reportSectionTitle}>
                业务链结果 <span className={reportSectionSub}>共 {chains.length} 条业务链</span>
              </h2>
            </div>
            <ChainResults run={run} />
          </div>
        ) : null}

        <div className="grid items-stretch gap-3 xl:grid-cols-[minmax(0,1.85fr)_minmax(290px,1fr)]">
          <StepDetailsCard
            steps={info.steps}
            selectedSteps={selectedSteps}
            select={select}
            onClearSteps={onClearSteps}
          />
          <CriteriaCard info={info} outcome={outcome} />
        </div>
      </section>

      <RawArchivePanel run={run} />
    </>
  )
}
