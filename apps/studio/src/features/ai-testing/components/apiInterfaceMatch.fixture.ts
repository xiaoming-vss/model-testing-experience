import type { MatchAction, MatchCandidate, MatchCatalogEntry, MatchRun, MatchSelection } from '../api/apiInterfaceMatch.api'

export const matchBase = '/v1/requirements/req/generation/api/interface-match'
const observed = {
  evidenceId: 'ev-create', sourceBlockId: 'materials-1', locator: '订单操作 §1',
  quote: '使用 POST /v1/orders 创建待支付订单。',
}
export function createInterface(version = 1): MatchCatalogEntry {
  return {
    interfaceId: 'if-create', recordVersion: version, definitionDigest: `digest-${version}`,
    softwareRepositoryId: 'repo-order', softwareRepositoryName: '订单服务', name: '创建订单',
    method: 'POST', fullPath: '/v1/orders', sourceVersion: 'commit-abc', description: '创建并返回订单标识',
    generatable: true, requestSummary: { bodyType: 'json', query: [], fields: ['item_id'] },
    responseSummary: { status: 201, fields: ['order_id'] },
  }
}

export function selectCreate(version = 1, origin: MatchSelection['origin'] = 'preselected'): MatchSelection {
  return { interfaceId: 'if-create', recordVersion: version, definitionDigest: `digest-${version}`, origin }
}

function action(actionId: string, verb: string, order = 1): MatchAction {
  return { actionId, verb, order, object: '订单', required: true, sourceBlockIds: ['materials-1'],
    stateTransition: verb === '创建' ? { from: null, to: '待支付' } : null, preconditions: [] }
}

export function matchRun(overrides: Partial<MatchCandidate & MatchRun> = {}): MatchRun & MatchCandidate {
  const run: MatchRun & MatchCandidate = {
    runId: 'run-1', attemptId: 'run-1', previousRunId: null, status: 'awaiting_confirmation', freshness: 'current',
    candidateId: 'candidate-1', candidateVersion: 'match-version-1', draftRevision: 0,
    repositories: [{ softwareRepositoryId: 'repo-order', name: '订单服务', status: 'complete' }],
    coverageToken: null, repositoryReviews: {}, invalidations: [],
    eligibleScenarioIds: ['sc-create'], selections: { create: selectCreate() },
    scenarios: [
      { scenarioId: 'sc-create', title: '创建待支付订单', actions: [action('create', '创建')], dependencies: [], unresolved: [] },
      { scenarioId: 'sc-cancel', title: '取消待支付订单', actions: [action('cancel', '取消')],
        dependencies: [{ fromActionId: 'create', toActionId: 'cancel', kind: 'data', binding: { valueName: '订单 ID' } }],
        unresolved: [] },
    ],
    evidence: [observed],
    coverageGaps: [{ code: 'cross_request_data', scenarioId: 'sc-cancel', actionId: 'cancel', detail: '创建结果的订单 ID 需传入取消请求' }],
    actionMatches: [
      { actionId: 'create', matchStatus: 'clear', preselectedRef: { interfaceId: 'if-create', recordVersion: 1 },
        assessments: [{ candidateRef: { interfaceId: 'if-create', recordVersion: 1 }, fit: 'direct', evidenceIds: ['ev-create'],
          differences: [{ judgment: 'supports', dimension: 'response', fieldPath: 'order_id', note: '响应含订单标识' }] }], unresolved: [] },
      { actionId: 'cancel', matchStatus: 'unmatched', preselectedRef: null, assessments: [], unresolved: [] },
    ],
    catalog: [createInterface()],
    ...overrides,
  }
  if (overrides.scenarios) {
    const scenarioIds = new Set(run.scenarios.map(item => item.scenarioId))
    const actionIds = new Set(run.scenarios.flatMap(item => item.actions.map(action => action.actionId)))
    run.actionMatches = run.actionMatches.filter(item => actionIds.has(item.actionId))
    run.coverageGaps = run.coverageGaps.filter(item => scenarioIds.has(item.scenarioId))
  }
  return run
}
