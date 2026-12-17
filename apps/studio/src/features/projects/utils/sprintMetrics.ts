import type {
  SprintDailyMetricsSnapshot,
  SprintDailyMetricsTestStats,
} from '@/services/api'

export function snapshotDate(snapshot?: SprintDailyMetricsSnapshot) {
  return snapshot?.snapshotDate ?? '-'
}

function testStats(stats?: SprintDailyMetricsTestStats) {
  return {
    total: stats?.total ?? 0,
    executed: stats?.executed ?? 0,
    unexecuted: stats?.pending ?? 0,
    success: stats?.success ?? 0,
    failed: stats?.failed ?? 0,
  }
}

export function normalizeDailyMetrics(snapshot?: SprintDailyMetricsSnapshot) {
  const functional = testStats(snapshot?.function)
  const apiStats = testStats(snapshot?.api)
  const uiStats = testStats(snapshot?.ui)
  const bugStats = snapshot?.bug

  return {
    snapshotDate: snapshotDate(snapshot),
    totalCases: functional.total + apiStats.total + uiStats.total,
    functional,
    api: apiStats,
    ui: uiStats,
    bug: {
      collected: Boolean(snapshot) && snapshot?.bug !== null,
      total: bugStats?.total ?? 0,
      resolved: bugStats?.resolved ?? 0,
      closed: bugStats?.closed ?? 0,
      unresolved: bugStats?.unresolved ?? 0,
      fatal: bugStats?.fatal ?? 0,
      severe: bugStats?.serious ?? 0,
      normal: bugStats?.normal ?? 0,
      hint: bugStats?.suggestion ?? 0,
    },
  }
}

export type NormalizedDailyMetrics = ReturnType<typeof normalizeDailyMetrics>

export function percentValue(value: number, total: number) {
  if (!total) return 0
  return Math.round((value / total) * 100)
}

export function percentOneDecimal(value: number, total: number) {
  if (!total) return 0
  return Math.round((value / total) * 1000) / 10
}

export function aggregateSprintMetrics(metrics: NormalizedDailyMetrics) {
  const executed = metrics.functional.executed + metrics.api.executed + metrics.ui.executed
  const unexecuted = metrics.functional.unexecuted + metrics.api.unexecuted + metrics.ui.unexecuted
  const success = metrics.functional.success + metrics.api.success + metrics.ui.success
  const failed = metrics.functional.failed + metrics.api.failed + metrics.ui.failed
  const handledBugs = metrics.bug.resolved + metrics.bug.closed

  return {
    totalCases: metrics.totalCases,
    executed,
    unexecuted,
    success,
    failed,
    executionRate: percentValue(executed, metrics.totalCases),
    passRate: executed > 0 ? percentOneDecimal(success, executed) : null,
    handledBugs,
    resolveRate: metrics.bug.collected && metrics.bug.total > 0 ? percentValue(handledBugs, metrics.bug.total) : null,
  }
}

export function computeLatestDeltas(history: NormalizedDailyMetrics[]) {
  if (history.length < 2) {
    return { executedDelta: null, unresolvedDelta: null }
  }
  const latest = history[history.length - 1]
  const previous = history[history.length - 2]
  const latestAgg = aggregateSprintMetrics(latest)
  const prevAgg = aggregateSprintMetrics(previous)

  return {
    executedDelta: latestAgg.executed - prevAgg.executed,
    unresolvedDelta: latest.bug.collected && previous.bug.collected
      ? latest.bug.unresolved - previous.bug.unresolved
      : null,
  }
}
