import { ClockCircleOutlined } from '@ant-design/icons'
import { Button, Select } from 'antd'
import { useState, type ReactNode } from 'react'
import type { TimeRange } from './PerfReportChart'

export type WindowSelection = TimeRange | number | null

const local = (ms: number) => {
  const date = new Date(ms)
  return new Date(ms - date.getTimezoneOffset() * 60_000).toISOString().slice(0, 19)
}

const pickerGroupClass = 'flex flex-wrap items-center gap-2 text-xs'

export function ReportTimePicker({
  range,
  selection,
  bounds,
  onChange,
  rightSlot,
}: {
  range: TimeRange
  bounds: TimeRange
  selection: WindowSelection
  onChange: (s: WindowSelection) => void
  rightSlot?: ReactNode
}) {
  const [error, setError] = useState('')
  const [draft, setDraft] = useState<[string, string] | null>(null)
  const values = draft ?? [local(range[0]), local(range[1])]

  function apply(s: WindowSelection) {
    setError('')
    setDraft(null)
    onChange(s)
  }

  return (
    <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
      <form
        className={pickerGroupClass}
        onSubmit={e => {
          e.preventDefault()
          const [a, b] = values.map(v => new Date(v).getTime())
          if (!Number.isFinite(a + b) || a >= b || a < Math.floor(bounds[0] / 1000) * 1000 || b > bounds[1]) {
            setError('请选择运行时间内的有效起止时间')
            return
          }
          apply([Math.max(a, bounds[0]), b])
        }}
      >
        <span className="inline-flex items-center gap-1.5 font-semibold text-[var(--srf-text)]">
          <ClockCircleOutlined className="text-[var(--srf-text-muted)]" />
          图表时间
        </span>
        <Select
          aria-label="时间范围"
          size="small"
          className="min-w-28"
          value={Array.isArray(selection) ? -1 : selection ?? 0}
          onChange={v => apply(v || null)}
          options={[
            { value: 0, label: '全程' },
            ...[30, 60, 300, 900, 1800]
              .filter(s => s * 1000 <= bounds[1] - bounds[0])
              .map(s => ({
                value: s,
                label: s === 30 ? '最近 30 秒' : `最近 ${s / 60} 分钟`,
              })),
            ...(Array.isArray(selection) ? [{ value: -1, label: '已锁定区间', disabled: true }] : []),
          ]}
        />
        {['开始时间', '结束时间'].map((label, index) => (
          <label key={label} className="flex items-center gap-1.5 text-[var(--srf-text-muted)]">
            {index === 1 ? <span>至</span> : null}
            <input
              aria-label={label}
              type="datetime-local"
              required
              step={1}
              className="h-7 rounded-md border border-[var(--srf-card-border)] bg-[var(--srf-card-meta-bg)] px-2 text-xs tabular-nums text-[var(--srf-text)] outline-none focus:border-[var(--srf-accent)]"
              value={values[index]}
              onChange={e => setDraft(index ? [values[0], e.target.value] : [e.target.value, values[1]])}
            />
          </label>
        ))}
        <Button size="small" type="primary" htmlType="submit">
          查询
        </Button>
        <Button size="small" onClick={() => apply(null)}>
          恢复全程
        </Button>
        {error ? (
          <span role="alert" className="text-[var(--srf-danger)]">
            {error}
          </span>
        ) : null}
      </form>
      {rightSlot ? <div className={pickerGroupClass}>{rightSlot}</div> : null}
    </div>
  )
}
