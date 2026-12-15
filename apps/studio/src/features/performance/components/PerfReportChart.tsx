import { useId, useRef, useState } from 'react'
import type { PointerEvent } from 'react'
import type { ReportTrend } from '../types'
import styles from '../styles/perf-report.module.css'

export type TimeRange = [number, number]
export type ChartControl = {
  range: TimeRange
  cursor: number | null
  setCursor: (stamp: number | null) => void
  zoom: (range: TimeRange | null) => void
}
type Line = ReportTrend & { label: string; color: string }

export const reportPanel =
  'min-w-0 rounded-xl border border-[var(--srf-card-border)] bg-[var(--srf-card)] p-3.5'
export const reportSectionTitle = 'm-0 text-sm font-semibold text-[var(--srf-text)]'
export const reportSectionSub = 'ml-1 text-xs font-normal text-[var(--srf-text-muted)]'
export const reportMutedMicro = 'text-[11px] text-[var(--srf-text-muted)]'
const legendValueClass = 'font-medium text-[var(--srf-text)]'

const time = (ms: number) => new Date(ms).toLocaleTimeString('zh-CN', { hour12: false })
const value = (n?: number | null) => (n == null ? '—' : n.toLocaleString('zh-CN', { maximumFractionDigits: 3 }))

function segments(points: ReportTrend['points']) {
  const groups: [number, number][][] = []
  let group: [number, number][] = []
  for (const [stamp, n] of points) {
    if (n == null) {
      group = []
      continue
    }
    if (!group.length) groups.push(group)
    group.push([stamp, n])
  }
  return groups
}

function latestOrCursor(points: ReportTrend['points'], cursor: number | null) {
  if (cursor == null) {
    for (let i = points.length - 1; i >= 0; i -= 1) {
      if (points[i][1] != null) return points[i]
    }
    return points.at(-1)
  }
  for (let i = points.length - 1; i >= 0; i -= 1) {
    if (points[i][0] <= cursor && points[i][1] != null) return points[i]
  }
  return points.find(([, n]) => n != null)
}

function ChartSvg({
  title,
  lines,
  control,
  height,
}: {
  title: string
  lines: Line[]
  control: ChartControl
  height: number
}) {
  const uid = useId().replace(/:/g, '')
  const { range: [from, to], cursor, setCursor, zoom } = control
  const drag = useRef<{ stamp: number; x: number } | null>(null)
  const [brush, setBrush] = useState<[number, number] | null>(null)

  const W = 560
  const padL = 42
  const padR = 10
  const padT = 14
  const padB = 24
  const plotW = W - padL - padR
  const plotH = height - padT - padB
  const baseY = padT + plotH
  const span = Math.max(1, to - from)
  const max = Math.max(0, ...lines.map(line => Math.max(0, ...line.points.map(([, n]) => n ?? 0))))
  const top = max ? Number((max * 1.15).toPrecision(3)) : 1
  const x = (t: number) => padL + (plotW * (t - from)) / span
  const y = (n: number) => baseY - (plotH * n) / top

  function pointerPoint(event: PointerEvent<SVGSVGElement>) {
    const bounds = event.currentTarget.getBoundingClientRect()
    const at = (W * (event.clientX - bounds.left)) / Math.max(1, bounds.width)
    const ratio = Math.min(1, Math.max(0, (at - padL) / plotW))
    return { stamp: Math.round(from + ratio * span), svgX: padL + ratio * plotW }
  }

  return (
    <svg
      viewBox={`0 0 ${W} ${height}`}
      className="block w-full cursor-crosshair touch-pan-y select-none"
      role="img"
      aria-label={title}
      onPointerDown={e => {
        if (e.button !== 0) return
        e.currentTarget.setPointerCapture?.(e.pointerId)
        const pt = pointerPoint(e)
        drag.current = { stamp: pt.stamp, x: pt.svgX }
        setBrush(null)
        setCursor(pt.stamp)
      }}
      onPointerMove={e => {
        const pt = pointerPoint(e)
        if (drag.current) {
          setBrush([Math.min(drag.current.x, pt.svgX), Math.max(drag.current.x, pt.svgX)])
          return
        }
        setCursor(pt.stamp)
      }}
      onPointerLeave={() => {
        if (!drag.current) setCursor(null)
      }}
      onPointerCancel={() => {
        drag.current = null
        setBrush(null)
        setCursor(null)
      }}
      onPointerUp={e => {
        const start = drag.current?.stamp ?? null
        const end = pointerPoint(e).stamp
        drag.current = null
        setBrush(null)
        setCursor(null)
        if (start != null && Math.abs(start - end) >= Math.max(1000, span / 100)) {
          zoom([Math.min(start, end), Math.max(start, end)])
        }
      }}
      onDoubleClick={() => zoom(null)}
    >
      <defs>
        {lines.map((line, idx) => (
          <linearGradient key={line.label} id={`perf-grad-${uid}-${idx}`} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={line.color} stopOpacity="0.28" />
            <stop offset="100%" stopColor={line.color} stopOpacity="0.02" />
          </linearGradient>
        ))}
      </defs>
      {[0, 1, 2, 3, 4].map(k => {
        const t = from + (span * k) / 4
        const n = (top * k) / 4
        const anchor = k === 0 ? 'start' : k === 4 ? 'end' : 'middle'
        return (
          <g key={k} fontSize="10.5" fill="var(--chart-axis)">
            <line x1={padL} y1={y(n)} x2={W - padR} y2={y(n)} stroke="var(--chart-grid)" strokeDasharray={k === 0 ? undefined : '3 3'} strokeWidth="1" />
            <text x={padL - 7} y={y(n) + 3.5} textAnchor="end" className="tabular-nums">{value(Number(n.toPrecision(3)))}</text>
            <text x={x(t)} y={height - 6} textAnchor={anchor} className="tabular-nums">{time(t)}</text>
          </g>
        )
      })}
      {lines.map((line, idx) => (
        <g key={line.label} fill={line.color}>
          {segments(line.points).map(group => {
            const firstX = x(group[0][0])
            if (group.length === 1) return <circle key={firstX} cx={firstX} cy={y(group[0][1])} r="3" />
            const pts = group.map(([t, n]) => `${x(t).toFixed(1)},${y(n).toFixed(1)}`).join(' ')
            const lastX = x(group[group.length - 1][0])
            return (
              <g key={firstX}>
                <polygon fill={`url(#perf-grad-${uid}-${idx})`} points={`${firstX.toFixed(1)},${baseY} ${pts} ${lastX.toFixed(1)},${baseY}`} />
                <polyline points={pts} fill="none" stroke={line.color} strokeWidth="1.8" strokeLinejoin="round" strokeLinecap="round" />
              </g>
            )
          })}
        </g>
      ))}
      {brush && brush[1] - brush[0] > 3 ? (
        <rect x={brush[0]} y={padT} width={brush[1] - brush[0]} height={plotH} fill="var(--srf-accent-soft)" stroke="var(--srf-accent)" strokeWidth="1" />
      ) : null}
      {cursor != null && cursor >= from && cursor <= to ? (
        <>
          <line x1={x(cursor)} y1={padT} x2={x(cursor)} y2={baseY} stroke="var(--srf-accent)" strokeDasharray="3 3" strokeWidth="1.2" />
          <rect x={Math.max(padL + 30, Math.min(W - padR - 30, x(cursor))) - 30} y={0} width="60" height="14" rx="3" fill="var(--chart-tooltip-bg)" stroke="var(--srf-accent-border)" />
          <text fill="var(--chart-tooltip-text)" x={Math.max(padL + 30, Math.min(W - padR - 30, x(cursor)))} y={10.5} fontSize="9.5" textAnchor="middle" className="tabular-nums">
            {time(cursor)}
          </text>
          {lines.map(line => {
            const pt = latestOrCursor(line.points, cursor)
            if (!pt || pt[1] == null) return null
            return <circle key={line.label} cx={x(pt[0])} cy={y(pt[1])} r="3.5" fill={line.color} stroke="var(--srf-card)" strokeWidth="1.5" />
          })}
        </>
      ) : null}
    </svg>
  )
}

function ChartLegend({ lines, cursor }: { lines: Line[]; cursor: number | null }) {
  return (
    <div className="mt-1.5 grid grid-cols-[minmax(0,1fr)_repeat(3,auto)] items-center gap-x-3 gap-y-1 border-t border-[var(--srf-divider)] pt-1.5 text-right text-[11.5px] tabular-nums">
      <span />
      <span className={reportMutedMicro}>最小</span>
      <span className={reportMutedMicro}>最大</span>
      <span className={reportMutedMicro}>{cursor == null ? '最新' : '光标处'}</span>
      {lines.map(line => {
        const samples = line.points.flatMap(([, n]) => (n == null ? [] : [n]))
        const current = latestOrCursor(line.points, cursor)
        return (
          <div className="contents" key={line.label}>
            <span className="flex min-w-0 items-center gap-1.5 text-left text-[var(--srf-text-secondary)]" title={line.label}>
              <span className="h-[3px] w-2.5 shrink-0 rounded-full" style={{ backgroundColor: line.color }} />
              <span className="truncate">{line.label}</span>
            </span>
            <span className={legendValueClass}>{value(samples.length ? Math.min(...samples) : null)}</span>
            <span className={legendValueClass}>{value(samples.length ? Math.max(...samples) : null)}</span>
            <span className="font-medium" style={{ color: cursor == null ? 'var(--srf-text)' : 'var(--srf-accent)' }}>
              {value(current?.[1])}
            </span>
          </div>
        )
      })}
    </div>
  )
}

export function PerfReportChart({
  title,
  lines,
  control,
  unitFallback,
  height = 160,
}: {
  title: string
  lines: Line[]
  control: ChartControl
  unitFallback?: string
  height?: number
}) {
  const unit = lines[0]?.unit || unitFallback || ''
  const singleReadout =
    lines.length === 1
      ? (() => {
          const pt = latestOrCursor(lines[0].points, control.cursor)
          return pt ? `${value(pt[1])}${unit ? ` ${unit}` : ''}` : ''
        })()
      : ''

  return (
    <section className={`${reportPanel} ${styles.chartCard} flex flex-col`}>
      <div className="mb-1.5 flex items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-1.5">
          <span className="truncate text-[13px] font-semibold text-[var(--srf-text)]">{title}</span>
          {unit ? (
            <span className="shrink-0 rounded bg-[var(--srf-chip)] px-1.5 py-0.5 font-mono text-[11px] leading-none text-[var(--srf-text-muted)]">
              {unit}
            </span>
          ) : null}
        </div>
        {singleReadout ? (
          <span className="shrink-0 text-xs font-semibold tabular-nums text-[var(--srf-text)]">{singleReadout}</span>
        ) : !lines.length ? (
          <span className="shrink-0 rounded bg-[var(--srf-chip)] px-1.5 py-0.5 text-[11px] leading-none text-[var(--srf-text-muted)]">
            无样点
          </span>
        ) : null}
      </div>

      {!lines.length ? (
        <div
          className={`${styles.emptyPlot} flex min-h-[156px] flex-1 flex-col items-center justify-center gap-1.5 px-4 text-center text-xs text-app-surface-text-muted`}
        >
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.4" aria-hidden="true" className="opacity-55">
            <path d="M3 17l5-5 4 4 9-9" />
            <path d="M3 20h18" />
          </svg>
          <span>暂无可用样点</span>
          <span className="text-[11px] opacity-75">所选时间窗口内未产生该维度监控指标</span>
        </div>
      ) : (
        <>
          <ChartSvg title={title} lines={lines} control={control} height={height} />
          <ChartLegend lines={lines} cursor={control.cursor} />
        </>
      )}
    </section>
  )
}
