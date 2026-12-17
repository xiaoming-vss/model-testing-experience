import { DatePicker, Empty, Spin } from 'antd'
import dayjs from 'dayjs'
import { SprintTrendChart } from './SprintTrendCharts'
import { aggregateSprintMetrics } from '../utils/sprintMetrics'
import {
  sprintCardHeaderClass,
  sprintCardTitleClass,
  sprintCountBadgeClass,
  sprintInlineGroupClass,
  sprintMetaNumClass,
  sprintPanelCardClass,
  sprintStrongTextClass,
  sprintValueRowClass,
} from '../utils/sprintSurfaceClasses'
import type { SprintDetailPageModel } from '../hooks/useSprintDetailPage'

const { RangePicker } = DatePicker

const RANGE_PRESETS = [
  { days: 7, label: '近 7 天' },
  { days: 14, label: '近 14 天' },
] as const

export function SprintTrendPanel({ page }: { page: SprintDetailPageModel }) {
  const {
    historyMetricsQuery,
    historyMetrics,
    historyDateRange,
    setHistoryDateRange,
  } = page

  const [rangeStart, rangeEnd] = historyDateRange
  const spanDays = Math.max(rangeEnd.startOf('day').diff(rangeStart.startOf('day'), 'day') + 1, 1)
  const today = dayjs()
  const activePresetDays = rangeEnd.isSame(today, 'day')
    ? RANGE_PRESETS.find((preset) => rangeEnd.diff(rangeStart, 'day') === preset.days - 1)?.days ?? null
    : null

  const latestHistory = historyMetrics[historyMetrics.length - 1]
  const latestAgg = latestHistory ? aggregateSprintMetrics(latestHistory) : null
  const coverageText = historyMetrics.length === 0
    ? '暂无快照'
    : historyMetrics.length === 1
      ? `已采集 1 / ${spanDays} 天快照 · 后续更新自动连线`
      : `已采集 ${historyMetrics.length} / ${spanDays} 天快照`

  return (
    <section className={`${sprintPanelCardClass} flex min-w-0 flex-1 flex-col`}>
      <div className={sprintCardHeaderClass}>
        <div className={sprintInlineGroupClass}>
          <h2 className={sprintCardTitleClass}>趋势历史</h2>
          <span className={sprintCountBadgeClass}>{coverageText}</span>
        </div>

        <div className={sprintInlineGroupClass}>
          <div className="inline-flex items-center rounded-[8px] border border-[var(--srf-card-border)] bg-[var(--srf-card-meta-bg)] p-0.5">
            {RANGE_PRESETS.map((preset) => {
              const active = activePresetDays === preset.days
              return (
                <button
                  key={preset.days}
                  type="button"
                  onClick={() => setHistoryDateRange([dayjs().subtract(preset.days - 1, 'day'), dayjs()])}
                  className={`cursor-pointer rounded-[6px] border px-2.5 py-0.5 text-[12px] font-medium leading-[18px] transition-colors ${
                    active
                      ? 'border-[var(--srf-accent-border)] bg-[var(--srf-accent-soft)] text-[var(--srf-accent)]'
                      : 'border-transparent bg-transparent text-[var(--srf-text-muted)] hover:text-[var(--srf-text)]'
                  }`}
                >
                  {preset.label}
                </button>
              )
            })}
          </div>
          <RangePicker
            allowClear={false}
            className="sprint-dashboard-range-picker w-[244px] flex-none"
            format="YYYY-MM-DD"
            value={historyDateRange}
            onChange={(dates) => {
              if (dates?.[0] && dates[1]) {
                setHistoryDateRange([dates[0], dates[1]])
              }
            }}
          />
        </div>
      </div>

      {historyMetricsQuery.isLoading ? (
        <div className="grid min-h-[210px] place-items-center p-4">
          <Spin />
        </div>
      ) : historyMetrics.length === 0 ? (
        <div className="p-6">
          <Empty description="暂无历史快照" image={Empty.PRESENTED_IMAGE_SIMPLE} />
        </div>
      ) : (
        <div className="grid flex-1 grid-cols-1 divide-y divide-[var(--srf-divider)] lg:grid-cols-2 lg:divide-x lg:divide-y-0">
          <div className="flex min-w-0 flex-col gap-2 p-4">
            <div className={sprintValueRowClass}>
              <span className="text-[13px] font-medium text-[var(--srf-text-secondary)]">用例执行趋势</span>
              {latestAgg ? (
                <span className={sprintMetaNumClass}>
                  最新 <strong className={sprintStrongTextClass}>{latestAgg.executed}</strong> / {latestAgg.totalCases} 已执行
                </span>
              ) : null}
            </div>
            <SprintTrendChart metric="cases" data={historyMetrics} dateRange={historyDateRange} />
          </div>

          <div className="flex min-w-0 flex-col gap-2 p-4">
            <div className={sprintValueRowClass}>
              <span className="text-[13px] font-medium text-[var(--srf-text-secondary)]">缺陷收敛趋势</span>
              {latestHistory ? (
                <span className={sprintMetaNumClass}>
                  {latestHistory.bug.collected ? (
                    <>
                      最新未解决{' '}
                      <strong className={`font-semibold ${latestHistory.bug.unresolved > 0 ? 'text-[var(--app-result-failed-text)]' : 'text-[var(--app-result-success-text)]'}`}>
                        {latestHistory.bug.unresolved}
                      </strong>
                      {' / '}共 {latestHistory.bug.total}
                    </>
                  ) : (
                    '未采集'
                  )}
                </span>
              ) : null}
            </div>
            <SprintTrendChart metric="bugs" data={historyMetrics} dateRange={historyDateRange} />
          </div>
        </div>
      )}
    </section>
  )
}
