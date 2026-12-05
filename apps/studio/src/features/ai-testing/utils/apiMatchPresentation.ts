import type { MatchAction, MatchCandidate, MatchScenario } from '../api/apiInterfaceMatch.api'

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

export function describeMatchScope(draft: MatchCandidate, included: MatchScenario[]) {
  const invalid = new Map(draft.invalidations.filter(item => item.actionId).map(item => [item.actionId, item]))
  const available = new Set(draft.eligibleScenarioIds)
  let validScenarios = included.filter(scenario => available.has(scenario.scenarioId))
  const initialCount = validScenarios.length
  const edges = draft.scenarios.flatMap(scenario => scenario.dependencies)
  const selectedActions = (scenario: MatchScenario) => scenario.actions.filter(
    action => draft.selections[action.actionId] && !invalid.has(action.actionId),
  )
  let actions = new Set<string>()
  while (true) {
    actions = new Set(validScenarios.flatMap(scenario => selectedActions(scenario).map(action => action.actionId)))
    const missing = new Set(edges.filter(edge => !actions.has(edge.fromActionId)).map(edge => edge.toActionId))
    const closed = validScenarios.filter(scenario => !selectedActions(scenario).some(action => missing.has(action.actionId)))
    if (closed.length === validScenarios.length) break
    validScenarios = closed
  }
  const unclosed = validScenarios.length !== initialCount
  const interfaces = new Map<string, { interfaceId: string; version: number; actionIds: string[] }>()
  for (const actionId of actions) {
    const selection = draft.selections[actionId]!
    const group = interfaces.get(selection.interfaceId) ?? {
      interfaceId: selection.interfaceId, version: selection.recordVersion, actionIds: [],
    }
    group.actionIds.push(actionId)
    interfaces.set(selection.interfaceId, group)
  }
  return { validScenarios, invalid, interfaces: [...interfaces.values()], unclosed,
    dependencies: edges.filter(edge => actions.has(edge.toActionId)) }
}
