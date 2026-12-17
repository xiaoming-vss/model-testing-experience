import {
  AppstoreOutlined,
  CheckCircleOutlined,
  CodeOutlined,
  DesktopOutlined,
  InfoCircleOutlined,
  WarningOutlined,
} from '@ant-design/icons'
import { Tooltip } from 'antd'
import type { ReactNode } from 'react'
import { StackedCaseBar } from './SprintKpiStrip'
import {
  aggregateSprintMetrics,
  percentOneDecimal,
  percentValue,
  type NormalizedDailyMetrics,
} from '../utils/sprintMetrics'
import {
  sprintCardHeaderClass,
  sprintCardTitleClass,
  sprintCardTitleGroupClass,
  sprintCountBadgeClass,
  sprintEmptyHeadingClass,
  sprintLegendDotItemClass,
  sprintMetaTextClass,
  sprintMutedUnitClass,
  sprintPanelCardClass,
  sprintPassRateClass,
  sprintSecondaryStrongClass,
  sprintStackGap2Class,
  sprintStackGap3Class,
  sprintStrongTextClass,
  sprintSubValueStrongClass,
  sprintTypeNameGroupClass,
} from '../utils/sprintSurfaceClasses'

type TestRowKey = 'functional' | 'api' | 'ui'

const TEST_TYPE_META: Record<TestRowKey, { title: string; icon: ReactNode; emptyHint: string }> = {
  functional: {
    title: '功能测试',
    icon: <AppstoreOutlined />,
    emptyHint: '由平台测试单产生，本迭代暂无测试单',
  },
  api: {
    title: 'API 测试',
    icon: <CodeOutlined />,
    emptyHint: '本迭代暂无 API 用例执行快照',
  },
  ui: {
    title: 'UI 测试',
    icon: <DesktopOutlined />,
    emptyHint: '本迭代暂无 UI 用例执行快照',
  },
}

function ExecutionTooltipContent({
  title,
  stats,
}: {
  title: string
  stats: NormalizedDailyMetrics['functional']
}) {
  return (
    <div className="flex min-w-[144px] flex-col gap-1 text-[12px] leading-[18px] tabular-nums">
      <div className="font-semibold">{title}</div>
      <div>用例总数：{stats.total}</div>
      <div>已执行：{stats.executed} ({percentValue(stats.executed, stats.total)}%)</div>
      <div>成功：{stats.success} ({percentValue(stats.success, stats.total)}%)</div>
      <div>失败：{stats.failed} ({percentValue(stats.failed, stats.total)}%)</div>
      <div>未执行：{stats.unexecuted} ({percentValue(stats.unexecuted, stats.total)}%)</div>
    </div>
  )
}

export function TestExecutionOverviewCard({ metrics }: { metrics: NormalizedDailyMetrics }) {
  const agg = aggregateSprintMetrics(metrics)
  const rows: Array<{ key: TestRowKey; stats: NormalizedDailyMetrics['functional'] }> = [
    { key: 'functional', stats: metrics.functional },
    { key: 'api', stats: metrics.api },
    { key: 'ui', stats: metrics.ui },
  ]

  return (
    <section className={`${sprintPanelCardClass} flex min-w-0 flex-col`}>
      <div className={sprintCardHeaderClass}>
        <div className={sprintCardTitleGroupClass}>
          <h2 className={sprintCardTitleClass}>测试执行概览</h2>
          <span className={sprintCountBadgeClass}>共 {agg.totalCases} 用例</span>
        </div>
        <div className="flex flex-wrap items-center gap-3 text-[12px] leading-[18px] text-[var(--srf-text-muted)]">
          <span className={sprintLegendDotItemClass}>
            <span className="h-2 w-2 rounded-full bg-[var(--app-result-success)]" />
            成功
          </span>
          <span className={sprintLegendDotItemClass}>
            <span className="h-2 w-2 rounded-full bg-[var(--app-result-failed)]" />
            失败
          </span>
          <span className={sprintLegendDotItemClass}>
            <span className="h-2 w-2 rounded-full bg-[var(--app-result-pending)]" />
            未执行
          </span>
        </div>
      </div>

      <div className="hidden grid-cols-[minmax(124px,1.05fr)_60px_minmax(150px,1.5fr)_68px_68px_56px] items-center gap-3 border-b border-[var(--srf-divider)] bg-[var(--srf-card-meta-bg)] px-4 py-2 text-[12px] font-medium leading-[18px] text-[var(--srf-text-muted)] sm:grid">
        <span>测试类型</span>
        <span className="text-right">总数</span>
        <span>执行与结果分布</span>
        <span className="text-right">执行率</span>
        <span className="text-right">通过率</span>
        <span className="text-right">失败</span>
      </div>

      <div className="flex flex-1 flex-col divide-y divide-[var(--app-list-row-border)]">
        {rows.map(({ key, stats }) => {
          const meta = TEST_TYPE_META[key]
          if (stats.total === 0) {
            return (
              <div
                key={key}
                className="grid grid-cols-1 items-center gap-2 px-4 py-3.5 transition-colors hover:bg-[var(--srf-hover)] sm:grid-cols-[minmax(124px,1.05fr)_60px_minmax(150px,1.5fr)_68px_68px_56px] sm:gap-3"
              >
                <div className={sprintTypeNameGroupClass}>
                  <span className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-[8px] bg-[var(--srf-card-meta-bg)] text-[15px] text-[var(--srf-text-muted)]">
                    {meta.icon}
                  </span>
                  <span className="truncate text-[13px] font-medium text-[var(--srf-text-muted)]">{meta.title}</span>
                </div>
                <span className="hidden text-right text-[14px] font-semibold tabular-nums text-[var(--srf-text-muted)] sm:inline">0</span>
                <div className="flex min-w-0 items-center justify-between gap-2 text-[12px] leading-[18px] text-[var(--srf-text-muted)] sm:col-span-4">
                  <span className="truncate">{meta.emptyHint}</span>
                  <span className="shrink-0 rounded-full bg-[var(--srf-card-meta-bg)] px-2 py-0.5 text-[12px]">未接入</span>
                </div>
              </div>
            )
          }

          const execRate = percentValue(stats.executed, stats.total)
          const passRate = stats.executed > 0 ? percentOneDecimal(stats.success, stats.executed) : null

          return (
            <Tooltip key={key} title={<ExecutionTooltipContent title={meta.title} stats={stats} />} placement="top">
              <div className="grid grid-cols-1 items-center gap-2.5 px-4 py-3.5 transition-colors hover:bg-[var(--srf-hover)] sm:grid-cols-[minmax(124px,1.05fr)_60px_minmax(150px,1.5fr)_68px_68px_56px] sm:gap-3">
                <div className="flex min-w-0 items-center justify-between gap-2.5 sm:justify-start">
                  <div className={sprintTypeNameGroupClass}>
                    <span className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-[8px] bg-[var(--srf-accent-soft)] text-[15px] text-[var(--srf-accent)]">
                      {meta.icon}
                    </span>
                    <div className="min-w-0">
                      <div className="truncate text-[13px] font-semibold text-[var(--srf-text)]">{meta.title}</div>
                      <div className="text-[12px] tabular-nums text-[var(--srf-text-muted)] sm:hidden">
                        共 {stats.total} · 已执行 {stats.executed}
                      </div>
                    </div>
                  </div>
                  <span className="text-[12px] font-semibold tabular-nums text-[var(--srf-text)] sm:hidden">{execRate}%</span>
                </div>

                <div className="hidden text-right text-[15px] font-semibold tabular-nums text-[var(--srf-text)] sm:block">
                  {stats.total}
                </div>

                <div className="flex min-w-0 flex-col gap-1.5">
                  <StackedCaseBar
                    success={stats.success}
                    failed={stats.failed}
                    unexecuted={stats.unexecuted}
                    total={stats.total}
                    heightClass="h-2"
                  />
                  <div className="flex items-center justify-between text-[12px] leading-4 tabular-nums text-[var(--srf-text-muted)]">
                    <span>成功 <strong className={sprintSecondaryStrongClass}>{stats.success}</strong></span>
                    <span>未执行 <strong className={sprintSecondaryStrongClass}>{stats.unexecuted}</strong></span>
                  </div>
                </div>

                <div className="hidden text-right text-[13px] font-semibold tabular-nums text-[var(--srf-text)] sm:block">
                  {execRate}%
                </div>

                <div className={`hidden text-right text-[13px] font-semibold tabular-nums sm:block ${sprintPassRateClass(passRate)}`}>
                  {passRate === null ? '—' : `${passRate}%`}
                </div>

                <div className="hidden justify-end sm:flex">
                  {stats.failed > 0 ? (
                    <span className="inline-flex items-center rounded-full border border-[var(--app-status-failed-border)] bg-[var(--app-status-failed-bg)] px-2 py-0.5 text-[12px] font-semibold leading-4 tabular-nums text-[var(--app-status-failed-text)]">
                      {stats.failed}
                    </span>
                  ) : (
                    <span className="text-[13px] tabular-nums text-[var(--srf-text-muted)]">0</span>
                  )}
                </div>
              </div>
            </Tooltip>
          )
        })}
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[var(--srf-divider)] bg-[var(--srf-card-meta-bg)] px-4 py-2.5 text-[12px] leading-[18px] tabular-nums text-[var(--srf-text-muted)]">
        <span>
          已执行 <strong className={sprintStrongTextClass}>{agg.executed}</strong> / {agg.totalCases}（完成率 {agg.executionRate}%）
        </span>
        <span>
          {agg.executed === 0 ? (
            '尚未开始执行，通过率待产生'
          ) : (
            <>
              已执行通过率 <strong className={`font-semibold ${sprintPassRateClass(agg.passRate)}`}>{agg.passRate}%</strong>
              {' · '}失败 <strong className={`font-semibold ${agg.failed > 0 ? 'text-[var(--app-result-failed-text)]' : 'text-[var(--srf-text)]'}`}>{agg.failed}</strong>
            </>
          )}
        </span>
      </div>
    </section>
  )
}

function DefectRiskBadge({ bug }: { bug: NormalizedDailyMetrics['bug'] }) {
  if (!bug.collected) {
    return <span className={sprintCountBadgeClass}>未采集</span>
  }
  const highRisk = bug.fatal + bug.severe
  if (bug.total === 0) {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-[var(--app-status-completed-border)] bg-[var(--app-status-completed-bg)] px-2 py-0.5 text-[12px] font-medium leading-[18px] text-[var(--app-status-completed-text)]">
        <CheckCircleOutlined /> 无缺陷
      </span>
    )
  }
  if (highRisk > 0 && bug.unresolved > 0) {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-[var(--app-status-failed-border)] bg-[var(--app-status-failed-bg)] px-2 py-0.5 text-[12px] font-medium leading-[18px] tabular-nums text-[var(--app-status-failed-text)]">
        <WarningOutlined /> 高危 {highRisk}
      </span>
    )
  }
  if (bug.unresolved > 0) {
    return (
      <span className="inline-flex items-center rounded-full border border-[var(--app-status-warning-border)] bg-[var(--app-status-warning-bg)] px-2 py-0.5 text-[12px] font-medium leading-[18px] tabular-nums text-[var(--app-status-warning-text)]">
        待处理 {bug.unresolved}
      </span>
    )
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-[var(--app-status-completed-border)] bg-[var(--app-status-completed-bg)] px-2 py-0.5 text-[12px] font-medium leading-[18px] text-[var(--app-status-completed-text)]">
      <CheckCircleOutlined /> 已清零
    </span>
  )
}

export function BugRiskOverviewCard({ bug }: { bug: NormalizedDailyMetrics['bug'] }) {
  if (!bug.collected) {
    return (
      <section className={`${sprintPanelCardClass} flex min-w-0 flex-col`}>
        <div className={sprintCardHeaderClass}>
          <h2 className={sprintCardTitleClass}>缺陷风险画像</h2>
          <DefectRiskBadge bug={bug} />
        </div>
        <div className="flex min-h-[196px] flex-1 flex-col items-center justify-center gap-2 p-6 text-center">
          <span className="inline-flex h-10 w-10 items-center justify-center rounded-full bg-[var(--srf-card-meta-bg)] text-[16px] text-[var(--srf-text-muted)]">
            <InfoCircleOutlined />
          </span>
          <div className={sprintEmptyHeadingClass}>缺陷数据未采集，暂不统计</div>
          <p className="m-0 max-w-[260px] text-[12px] leading-5 text-[var(--srf-text-muted)]">
            当前快照未包含 Bug 统计，请确认缺陷源同步配置后点击“更新数据”。
          </p>
        </div>
      </section>
    )
  }

  const statuses = [
    { key: 'unresolved', label: '未解决', value: bug.unresolved, dotClass: 'bg-[var(--app-result-failed)]' },
    { key: 'resolved', label: '已解决', value: bug.resolved, dotClass: 'bg-[var(--app-result-success)]' },
    { key: 'closed', label: '已关闭', value: bug.closed, dotClass: 'bg-[var(--chart-total)]' },
  ]
  const severities = [
    { key: 'fatal', label: '致命', value: bug.fatal, barClass: 'bg-[var(--chart-negative)]', labelTone: bug.fatal > 0 ? 'font-semibold text-[var(--app-result-failed-text)]' : 'text-[var(--srf-text-secondary)]' },
    { key: 'severe', label: '严重', value: bug.severe, barClass: 'bg-[var(--chart-pending)]', labelTone: bug.severe > 0 ? 'text-[var(--app-result-warning-text)]' : 'text-[var(--srf-text-secondary)]' },
    { key: 'normal', label: '一般', value: bug.normal, barClass: 'bg-[var(--chart-total)]', labelTone: 'text-[var(--srf-text-secondary)]' },
    { key: 'hint', label: '提示', value: bug.hint, barClass: 'bg-[var(--chart-severity-hint)]', labelTone: 'text-[var(--srf-text-secondary)]' },
  ]
  const resolveRate = percentValue(bug.resolved + bug.closed, bug.total)

  return (
    <section className={`${sprintPanelCardClass} flex min-w-0 flex-col`}>
      <div className={sprintCardHeaderClass}>
        <h2 className={sprintCardTitleClass}>缺陷风险画像</h2>
        <DefectRiskBadge bug={bug} />
      </div>

      <div className="flex flex-1 flex-col justify-between gap-4 p-4">
        {bug.total === 0 ? (
          <div className="flex items-center justify-between gap-3 rounded-[8px] border border-[var(--srf-divider)] bg-[var(--srf-card-meta-bg)] px-3.5 py-3">
            <div className="flex items-center gap-2.5">
              <span className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-[var(--app-status-completed-bg)] text-[14px] text-[var(--app-status-completed-text)]">
                <CheckCircleOutlined />
              </span>
              <div>
                <div className={sprintEmptyHeadingClass}>当前无缺陷记录</div>
                <div className={sprintMetaTextClass}>未发现待修复或历史 Bug</div>
              </div>
            </div>
            <span className="text-[18px] font-bold tabular-nums text-[var(--srf-text-muted)]">0</span>
          </div>
        ) : (
          <div className={sprintStackGap3Class}>
            <div className="flex items-baseline justify-between gap-2 text-[12px] leading-[18px] text-[var(--srf-text-muted)]">
              <span>处理状态分布</span>
              <span className="tabular-nums">
                总计 <strong className={sprintSubValueStrongClass}>{bug.total}</strong>
                {' · '}收敛率 <strong className="font-semibold text-[var(--app-result-success-text)]">{resolveRate}%</strong>
              </span>
            </div>
            <div className="flex h-2.5 w-full gap-0.5 overflow-hidden rounded-full bg-[var(--app-progress-track)]">
              {statuses.map((item) => (
                item.value > 0 ? (
                  <span
                    key={item.key}
                    className={`h-full ${item.dotClass}`}
                    style={{ width: `${percentOneDecimal(item.value, bug.total)}%` }}
                  />
                ) : null
              ))}
            </div>
            <div className="grid grid-cols-3 gap-2">
              {statuses.map((item) => (
                <div
                  key={item.key}
                  className="rounded-[8px] border border-[var(--srf-divider)] bg-[var(--srf-card-meta-bg)] px-2.5 py-2"
                >
                  <div className="flex items-center gap-1.5 text-[12px] leading-[18px] text-[var(--srf-text-muted)]">
                    <span className={`h-2 w-2 shrink-0 rounded-full ${item.dotClass}`} />
                    <span>{item.label}</span>
                  </div>
                  <div className="mt-1 flex items-baseline gap-1.5 tabular-nums">
                    <strong className={`text-[16px] font-bold leading-5 ${item.key === 'unresolved' && item.value > 0 ? 'text-[var(--app-result-failed-text)]' : 'text-[var(--srf-text)]'}`}>
                      {item.value}
                    </strong>
                    <span className={sprintMutedUnitClass}>{percentValue(item.value, bug.total)}%</span>
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}

        <div className="flex flex-col gap-2.5 border-t border-[var(--srf-divider)] pt-3">
          <div className="flex items-center justify-between text-[12px] leading-[18px] text-[var(--srf-text-muted)]">
            <span>严重程度分布</span>
            <span className="tabular-nums">{bug.total > 0 ? `共 ${bug.total} 个缺陷` : '各项均为 0'}</span>
          </div>
          <div className={sprintStackGap2Class}>
            {severities.map((item) => {
              const rate = percentValue(item.value, bug.total)
              return (
                <div key={item.key} className="grid grid-cols-[36px_minmax(0,1fr)_74px] items-center gap-2.5 text-[12px] leading-[18px] tabular-nums">
                  <span className={item.labelTone}>{item.label}</span>
                  <div className="h-1.5 w-full overflow-hidden rounded-full bg-[var(--app-progress-track)]">
                    {item.value > 0 ? (
                      <span
                        className={`block h-full rounded-full ${item.barClass}`}
                        style={{ width: `${Math.max(rate, 4)}%` }}
                      />
                    ) : null}
                  </div>
                  <span className="text-right">
                    <strong className={item.value > 0 ? sprintStrongTextClass : 'font-normal text-[var(--srf-text-muted)]'}>
                      {item.value}
                    </strong>
                    <span className="text-[var(--srf-text-muted)]"> ({rate}%)</span>
                  </span>
                </div>
              )
            })}
          </div>
        </div>
      </div>
    </section>
  )
}
