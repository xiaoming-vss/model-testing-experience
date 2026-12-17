import { Tooltip as RechartsTooltip } from 'recharts'
import { sprintChartTheme as chartTheme } from '../utils/sprintChartTheme'

export interface TrendSeriesItem {
  key: string
  label: string
  color: string
  dashed?: boolean
}

export function SprintChartTooltip() {
  return (
    <RechartsTooltip
      contentStyle={{
        backgroundColor: chartTheme.tooltipBackground,
        borderColor: chartTheme.tooltipBorder,
        borderRadius: 10,
        color: chartTheme.tooltipText,
      }}
      labelStyle={{ color: chartTheme.tooltipText, fontWeight: 600 }}
    />
  )
}

export function SprintSeriesLegend({
  items,
  hiddenKeys,
  onToggle,
}: {
  items: TrendSeriesItem[]
  hiddenKeys: Set<string>
  onToggle: (key: string) => void
}) {
  return (
    <div className="mt-1 flex flex-wrap items-center justify-center gap-1.5">
      {items.map((item) => {
        const hidden = hiddenKeys.has(item.key)
        return (
          <button
            key={item.key}
            type="button"
            aria-pressed={!hidden}
            onClick={() => onToggle(item.key)}
            className={`inline-flex cursor-pointer items-center gap-1.5 rounded-[6px] border-0 bg-transparent px-2 py-0.5 text-[12px] leading-[18px] text-[var(--srf-text-secondary)] transition-colors hover:bg-[var(--srf-hover)] ${hidden ? 'line-through opacity-40' : ''}`}
          >
            <span
              className="inline-block h-0.5 w-2.5 rounded-full"
              style={
                item.dashed
                  ? { borderTop: `2px dashed ${item.color}`, background: 'transparent' }
                  : { background: item.color }
              }
            />
            <span>{item.label}</span>
          </button>
        )
      })}
    </div>
  )
}
