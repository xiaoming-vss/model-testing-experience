import type { MatchAction, MatchScenario } from '../api/apiInterfaceMatch.api'

const actionLabel = (action: MatchAction) => `${action.order}. ${action.verb}${action.object}`

export const gapLabels: Record<string, string> = {
  sequence_not_executed: '跨请求顺序',
  cross_request_state: '跨请求状态',
  cross_request_data: '跨请求传值',
}
export function matchActionLabels(scenarios: MatchScenario[]) {
  return new Map(scenarios.flatMap(scenario => scenario.actions.map(action => [
    action.actionId, `${scenario.title} · ${actionLabel(action)}`,
  ])))
}
