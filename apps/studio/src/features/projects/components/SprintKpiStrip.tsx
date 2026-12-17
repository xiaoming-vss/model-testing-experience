import {
  aggregateSprintMetrics,
  computeLatestDeltas,
  percentOneDecimal,
  type NormalizedDailyMetrics,
} from '../utils/sprintMetrics'
import {
  sprintMetaNumClass,
  sprintMetaTextClass,
  sprintPanelCardClass,
  sprintPassRateClass,
  sprintSecondaryStrongClass,
  sprintValueRowClass,
} from '../utils/sprintSurfaceClasses'

function DeltaBadge({ delta, invert = false }: { delta: number; invert?: boolean }) {
  const positive = invert ? delta < 0 : delta > 0
  const toneClass = positive
    ? 'bg-[var(--app-status-completed-bg)] text-[var(--app-status-completed-text)]'
    : 'bg-[var(--app-status-failed-bg)] text-[var(--app-status-failed-text)]'
  return (
    <span className={`rounded px-1.5 py-0.5 text-[12px] leading-4 tabular-nums ${toneClass}`}>
      较昨日 {delta > 0 ? `+${delta}` : delta}
    </span>
  )
}

export function StackedCaseBar({
  success,
  failed,
  unexecuted,
  total,
  heightClass = 'h-1.5',
}: {
  success: number
  failed: number
  unexecuted: number
  total: number
  heightClass?: string
}) {
  const passWidth = percentOneDecimal(success, total)
  const failWidth = percentOneDecimal(failed, total)
  const pendingWidth = percentOneDecimal(unexecuted, total)

  return (
    <div className={`flex w-full gap-px overflow-hidden rounded-full bg-[var(--app-progress-track)] ${heightClass}`}>
      {passWidth > 0 ? <span className="h-full bg-[var(--app-result-success)]" style={{ width: `${passWidth}%` }} /> : null}
      {failWidth > 0 ? <span className="h-full bg-[var(--app-result-failed)]" style={{ width: `${failWidth}%` }} /> : null}
      {pendingWidth > 0 ? <span className="h-full bg-[var(--app-result-pending)] opacity-70" style={{ width: `${pendingWidth}%` }} /> : null}
    </div>
  )
}

export function SprintKpiStrip({
  metrics,
  history,
}: {
  metrics: NormalizedDailyMetrics
  history: NormalizedDailyMetrics[]
}) {
  const agg = aggregateSprintMetrics(metrics)
  const { executedDelta, unresolvedDelta } = computeLatestDeltas(history)
  const unresolvedTone = !metrics.bug.collected
    ? 'text-[var(--srf-text-muted)]'
    : metrics.bug.unresolved > 0
      ? 'text-[var(--app-result-failed-text)]'
      : 'text-[var(--app-result-success-text)]'
  const resolveTone = agg.resolveRate === null
    ? 'text-[var(--srf-text-muted)]'
    : agg.resolveRate >= 85
      ? 'text-[var(--app-result-success-text)]'
      : 'text-[var(--srf-text)]'

  return (
    <section
      aria-label="迭代核心指标"
      className={`${sprintPanelCardClass} grid grid-cols-1 divide-y divide-[var(--srf-divider)] sm:grid-cols-2 lg:grid-cols-4 lg:divide-x lg:divide-y-0`}
    >
      <div className="flex min-w-0 flex-col justify-between gap-2.5 p-4">
        <div className="flex items-center justify-between gap-2 text-[12px] leading-[18px] text-[var(--srf-text-muted)]">
          <span>执行完成率</span>
          {executedDelta !== null && executedDelta !== 0
            ? <DeltaBadge delta={executedDelta} />
            : <span className="tabular-nums">总用例 {agg.totalCases}</span>}
        </div>
        <div className={sprintValueRowClass}>
          <strong className="text-[26px] font-bold leading-8 tabular-nums text-[var(--srf-text)]">
            {agg.executionRate}%
          </strong>
          <span className={sprintMetaNumClass}>
            已执行 {agg.executed} / {agg.totalCases}
          </span>
        </div>
        <StackedCaseBar
          success={agg.success}
          failed={agg.failed}
          unexecuted={agg.unexecuted}
          total={agg.totalCases}
        />
      </div>

      <div className="flex min-w-0 flex-col justify-between gap-2.5 p-4 sm:border-l sm:border-[var(--srf-divider)] lg:border-l-0">
        <div className="flex items-center justify-between gap-2 text-[12px] leading-[18px] text-[var(--srf-text-muted)]">
          <span>执行通过率</span>
          <span>基于已执行</span>
        </div>
        <div className={sprintValueRowClass}>
          <strong className={`text-[26px] font-bold leading-8 tabular-nums ${sprintPassRateClass(agg.passRate)}`}>
            {agg.passRate === null ? '—' : `${agg.passRate}%`}
          </strong>
          {agg.failed > 0 ? (
            <span className="rounded bg-[var(--app-status-failed-bg)] px-1.5 py-0.5 text-[12px] font-medium leading-4 tabular-nums text-[var(--app-status-failed-text)]">
              失败 {agg.failed}
            </span>
          ) : (
            <span className={sprintMetaTextClass}>
              {agg.executed > 0 ? '无失败用例' : '待执行'}
            </span>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-3 text-[12px] leading-[18px] tabular-nums text-[var(--srf-text-muted)]">
          <span>成功 <strong className="font-semibold text-[var(--app-result-success-text)]">{agg.success}</strong></span>
          <span>失败 <strong className={`font-semibold ${agg.failed > 0 ? 'text-[var(--app-result-failed-text)]' : 'text-[var(--srf-text-secondary)]'}`}>{agg.failed}</strong></span>
          <span>未执行 <strong className={sprintSecondaryStrongClass}>{agg.unexecuted}</strong></span>
        </div>
      </div>

      <div className="flex min-w-0 flex-col justify-between gap-2.5 p-4 sm:border-t sm:border-[var(--srf-divider)] lg:border-t-0">
        <div className="flex items-center justify-between gap-2 text-[12px] leading-[18px] text-[var(--srf-text-muted)]">
          <span>待处理缺陷</span>
          {unresolvedDelta !== null && unresolvedDelta !== 0 ? (
            <DeltaBadge delta={unresolvedDelta} invert />
          ) : (
            <span className="tabular-nums">{metrics.bug.collected ? `总计 ${metrics.bug.total}` : '未采集'}</span>
          )}
        </div>
        <div className={sprintValueRowClass}>
          <strong className={`text-[26px] font-bold leading-8 tabular-nums ${unresolvedTone}`}>
            {metrics.bug.collected ? metrics.bug.unresolved : '—'}
          </strong>
          {metrics.bug.collected && (metrics.bug.fatal > 0 || metrics.bug.severe > 0) ? (
            <span className="text-[12px] leading-[18px] tabular-nums text-[var(--app-result-warning-text)]">
              致命 {metrics.bug.fatal} · 严重 {metrics.bug.severe}
            </span>
          ) : (
            <span className={sprintMetaTextClass}>
              {metrics.bug.collected ? '无高危缺陷' : '未同步缺陷源'}
            </span>
          )}
        </div>
        <div className={sprintMetaNumClass}>
          {metrics.bug.collected
            ? `已解决 ${metrics.bug.resolved} · 已关闭 ${metrics.bug.closed}`
            : '缺陷未采集，暂不统计'}
        </div>
      </div>

      <div className="flex min-w-0 flex-col justify-between gap-2.5 p-4 sm:border-l sm:border-t sm:border-[var(--srf-divider)] lg:border-t-0">
        <div className="flex items-center justify-between gap-2 text-[12px] leading-[18px] text-[var(--srf-text-muted)]">
          <span>缺陷收敛率</span>
          <span>已解决 + 已关闭</span>
        </div>
        <div className={sprintValueRowClass}>
          <strong className={`text-[26px] font-bold leading-8 tabular-nums ${resolveTone}`}>
            {agg.resolveRate === null ? '—' : `${agg.resolveRate}%`}
          </strong>
          <span className={sprintMetaNumClass}>
            {metrics.bug.collected ? `${agg.handledBugs} / ${metrics.bug.total}` : '—'}
          </span>
        </div>
        <div className="h-1.5 w-full overflow-hidden rounded-full bg-[var(--app-progress-track)]">
          {agg.resolveRate !== null && agg.resolveRate > 0 ? (
            <span className="block h-full rounded-full bg-[var(--app-result-success)]" style={{ width: `${agg.resolveRate}%` }} />
          ) : null}
        </div>
      </div>
    </section>
  )
}
