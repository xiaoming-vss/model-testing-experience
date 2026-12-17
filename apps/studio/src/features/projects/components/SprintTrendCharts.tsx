import { InfoCircleOutlined } from '@ant-design/icons'
import dayjs, { type Dayjs } from 'dayjs'
import { useId, useState } from 'react'
import {
  Area,
  AreaChart,
  CartesianGrid,
  ReferenceLine,
  ResponsiveContainer,
  XAxis,
  YAxis,
} from 'recharts'
import {
  SprintChartTooltip,
  SprintSeriesLegend,
  type TrendSeriesItem,
} from './SprintChartPrimitives'
import { sprintChartTheme } from '../utils/sprintChartTheme'
import {
  aggregateSprintMetrics,
  type NormalizedDailyMetrics,
} from '../utils/sprintMetrics'

const MAX_FULL_AXIS_DAYS = 31

function formatAxisDate(raw: string) {
  return dayjs(raw).isValid() ? dayjs(raw).format('MM-DD') : raw
}

function buildTimelineSlots(data: NormalizedDailyMetrics[], [start, end]: [Dayjs, Dayjs]) {
  const spanDays = end.startOf('day').diff(start.startOf('day'), 'day') + 1
  if (spanDays < 2 || spanDays > MAX_FULL_AXIS_DAYS) {
    return data.map(snapshot => ({ date: formatAxisDate(snapshot.snapshotDate), snapshot }))
  }
  const byIso = new Map<string, NormalizedDailyMetrics>()
  for (const item of data) {
    const parsed = dayjs(item.snapshotDate)
    if (parsed.isValid()) byIso.set(parsed.format('YYYY-MM-DD'), item)
  }
  return Array.from({ length: spanDays }, (_, index) => {
    const current = start.add(index, 'day')
    return { date: current.format('MM-DD'), snapshot: byIso.get(current.format('YYYY-MM-DD')) }
  })
}

function toggleKeyWithFloor(prev: Set<string>, key: string, totalCount: number) {
  const next = new Set(prev)
  if (next.has(key)) {
    next.delete(key)
  } else if (next.size < totalCount - 1) {
    next.add(key)
  }
  return next
}

const CASE_SERIES: TrendSeriesItem[] = [
  { key: 'total', label: '总数', color: sprintChartTheme.total, dashed: true },
  { key: 'executed', label: '已执行', color: sprintChartTheme.success },
  { key: 'success', label: '成功', color: sprintChartTheme.positive },
  { key: 'pending', label: '未执行', color: sprintChartTheme.pending },
  { key: 'failed', label: '失败', color: sprintChartTheme.negative },
]

const BUG_SERIES: TrendSeriesItem[] = [
  { key: 'total', label: 'Bug 总数', color: sprintChartTheme.total, dashed: true },
  { key: 'unresolved', label: '未解决', color: sprintChartTheme.negative },
  { key: 'resolved', label: '已解决', color: sprintChartTheme.positive },
  { key: 'closed', label: '已关闭', color: sprintChartTheme.success },
]

export function SprintTrendChart({ metric, data, dateRange }: {
  metric: 'cases' | 'bugs'
  data: NormalizedDailyMetrics[]
  dateRange: [Dayjs, Dayjs]
}) {
  const [hiddenKeys, setHiddenKeys] = useState<Set<string>>(() => new Set())
  const gradId = `sprint-${metric}-${useId().replace(/:/g, '')}`
  const bugs = metric === 'bugs'
  const series = bugs ? BUG_SERIES : CASE_SERIES
  const primaryKey = bugs ? 'unresolved' : 'success'
  const fillColor = bugs ? sprintChartTheme.negative : sprintChartTheme.positive

  if (bugs && !data.some((item) => item.bug.collected)) {
    return (
      <div className="flex h-[242px] flex-col items-center justify-center gap-1.5 rounded-[8px] border border-[var(--srf-divider)] bg-[var(--srf-card-meta-bg)] text-[12px] text-[var(--srf-text-muted)]">
        <InfoCircleOutlined className="text-[15px]" />
        <span>未采集缺陷数据，暂无 Bug 趋势</span>
      </div>
    )
  }

  const chartData = buildTimelineSlots(data, dateRange).map(({ date, snapshot }) => {
    if (bugs) {
      const bug = snapshot?.bug
      return bug?.collected
        ? { date, total: bug.total, resolved: bug.resolved, closed: bug.closed, unresolved: bug.unresolved }
        : { date, total: null, resolved: null, closed: null, unresolved: null }
    }
    const agg = snapshot && aggregateSprintMetrics(snapshot)
    return {
      date,
      total: agg?.totalCases ?? null,
      executed: agg?.executed ?? null,
      pending: agg?.unexecuted ?? null,
      success: agg?.success ?? null,
      failed: agg?.failed ?? null,
    }
  })
  const collected = chartData.filter(row => row.total !== null)
  const singleMarkerDate = collected.length === 1 ? collected[0].date : null

  return (
    <div className="sprint-trend-chart-wrap flex min-h-0 flex-1 flex-col">
      <div className="sprint-overview-chart-host relative min-h-[210px] w-full min-w-0 flex-1">
        <div className="absolute inset-0">
          <ResponsiveContainer width="100%" height="100%">
          <AreaChart data={chartData} syncId="sprint-trend-history" margin={{ top: 10, right: 16, left: -12, bottom: 0 }}>
            <defs>
              <linearGradient id={gradId} x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor={fillColor} stopOpacity={bugs ? 0.2 : 0.22} />
                <stop offset="100%" stopColor={fillColor} stopOpacity={0.01} />
              </linearGradient>
            </defs>
            <CartesianGrid stroke={sprintChartTheme.grid} vertical={false} />
            <XAxis dataKey="date" padding={{ left: 16, right: 16 }} axisLine={false} tickLine={false} tick={{ fill: sprintChartTheme.axis, fontSize: 12 }} />
            <YAxis axisLine={false} tickLine={false} tick={{ fill: sprintChartTheme.axis, fontSize: 12 }} allowDecimals={false} domain={bugs ? [0, (dataMax: number) => Math.max(dataMax, 4)] : undefined} />
            {singleMarkerDate ? (
              <ReferenceLine x={singleMarkerDate} stroke={sprintChartTheme.total} strokeOpacity={0.35} strokeDasharray="3 3" />
            ) : null}
            <SprintChartTooltip />
            {series.map(({ key, label, color, dashed }) => {
              if (hiddenKeys.has(key)) return null
              const primary = key === primaryKey
              return <Area
                key={key}
                name={label}
                type="monotone"
                dataKey={key}
                stroke={color}
                strokeWidth={primary ? 2.2 : dashed ? 1.8 : 2}
                strokeDasharray={dashed ? '4 3' : undefined}
                fill={primary ? `url(#${gradId})` : 'none'}
                dot={{ r: singleMarkerDate ? 4.5 : 2.5 }}
                activeDot={primary || dashed ? { r: 5 } : true}
              />
            })}
          </AreaChart>
          </ResponsiveContainer>
        </div>
      </div>
      <SprintSeriesLegend
        items={series}
        hiddenKeys={hiddenKeys}
        onToggle={(key) => setHiddenKeys((prev) => toggleKeyWithFloor(prev, key, series.length))}
      />
    </div>
  )
}
