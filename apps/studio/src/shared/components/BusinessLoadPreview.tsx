type Stage = { target: number; rampSec: number; holdSec: number }

export function BusinessLoadPreview({rate, duration, stages, down = 0, unit}: {
  rate: number; duration: number; stages?: Stage[]; down?: number; unit: string
}) {
  const points = [{ t: 0, v: stages ? 0 : rate }]
  let elapsed = 0
  for (const stage of stages ?? []) {
    elapsed += stage.rampSec
    points.push({ t: elapsed, v: stage.target })
    elapsed += stage.holdSec
    points.push({ t: elapsed, v: stage.target })
  }
  if (!stages) points.push({ t: duration, v: rate })
  if (stages && down) points.push({ t: elapsed + down, v: 0 })
  const end = points[points.length - 1].t
  const peak = Math.max(...points.map(p => p.v))
  if (!end || !peak) return null
  const curve = points.map(p => (p.t / end * 600) + ',' + (104 - p.v / peak * 94)).join(' ')
  return <figure className="m-0 rounded-lg border border-app-surface-border p-3">
    <figcaption className="flex justify-between text-xs"><b>负载曲线预览</b><span>峰值 {peak} {unit} · {end} 秒</span></figcaption>
    <svg viewBox="0 0 600 108" preserveAspectRatio="none" className="mt-2 h-28 w-full text-app-accent" role="img" aria-label="目标负载随时间变化">
      <path d="M0 10H600M0 57H600M0 104H600" stroke="var(--chart-grid)" strokeDasharray="3 4"/>
      <polygon points={'0,104 '+curve+' 600,104'} fill="currentColor" fillOpacity=".1"/>
      <polyline points={curve} fill="none" stroke="currentColor" strokeWidth="2" vectorEffect="non-scaling-stroke"/>
    </svg>
    <div className="flex justify-between text-xs text-app-surface-text-muted"><span>0 秒</span><span>{end} 秒</span></div>
  </figure>
}
