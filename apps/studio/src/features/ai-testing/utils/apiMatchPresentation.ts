import type { MatchAction, MatchScenario } from '../api/apiInterfaceMatch.api'

export const actionLabel = (action: MatchAction) => `${action.order}. ${action.verb}${action.object}`
export const interfaceKey = (id: string, version: number) => `${id}:${version}`

export const dependencyLabels = { sequence: '跨请求顺序', state: '跨请求状态', data: '跨请求传值' }
export const gapLabels: Record<string, string> = {
  sequence_not_executed: dependencyLabels.sequence,
  cross_request_state: dependencyLabels.state,
  cross_request_data: dependencyLabels.data,
}
export function matchActionLabels(scenarios: MatchScenario[]) {
  return new Map(scenarios.flatMap(scenario => scenario.actions.map(action => [
    action.actionId, `${scenario.title} · ${actionLabel(action)}`,
  ])))
}
