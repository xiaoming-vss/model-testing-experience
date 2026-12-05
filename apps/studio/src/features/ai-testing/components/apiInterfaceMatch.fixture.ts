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
    ...(verb === '创建' ? { stateTransition: { to: '待支付' } } : {}), preconditions: [] }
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

export const longPrecondition = '任务已创建且仍处于可配置阶段。任务标题栏展示自动标注总开关及语义标注、二维标注、三维标注和深度信息四个子开关。刷新任务详情后应读取最后一次保存的配置，已有作业继续使用创建时冻结的配置快照。'

export function longMatchRun() {
  const titles = [
    '任务详情页自动标注总开关与四个二级子开关配置',
    '创建标注处理任务并保存处理模式与输入范围',
    '查询阶段产物以及对应的模型处理状态',
    '切换切片产物的可见性并检查历史版本',
    '查看任务执行失败的原因并隔离失败数据',
    '从已处理数据重新生成模型标注结果',
    '按批次校验模型处理结果的字段一致性',
    '重新打开任务后恢复操作记录及处理进度',
  ]
  const masterActions = [
    ['查看', '任务详情中的自动标注总开关和四个二级子开关状态'],
    ['开启', '自动标注总开关并联动四个二级子开关'],
    ['关闭', '自动标注总开关及其控制的全部子开关'],
    ['设置', '各二级子开关的独立状态并同步总开关'],
  ]
  const missing = { code: 'cross_request_data', scenarioId: 'scenario-1', actionId: 'action-1-2',
    detail: '首次查询响应的任务标识必须写入后续更新请求，单请求用例无法验证两次请求之间的状态延续。' }
  const scenarios: MatchCandidate['scenarios'] = titles.map((title, index) => {
    const seq = index + 1
    const actions = (index === 0 ? masterActions : [['执行', title]]).map(([verb, object], order) => ({
      ...action(`action-${seq}-${order + 1}`, verb, order + 1),
      object,
      preconditions: [
        { constraintId: `rule-${seq}-${order + 1}`, text: longPrecondition, basisStatus: 'explicit' },
        { constraintId: `frozen-${seq}-${order + 1}`, text: '已创建作业禁止覆盖处理配置，需保留切换之前的标注数据并记录操作人。', basisStatus: 'needs_confirmation' },
      ],
      stateTransition: { from: '配置待确认', to: '本次修改已保存，已创建作业保持原配置' },
    }))
    return {
      scenarioId: `scenario-${seq}`, title, actions, unresolved: index === 0 ? [missing] : [],
      dependencies: index === 0 ? actions.slice(1).map((item, position) => ({
        fromActionId: actions[position].actionId, toActionId: item.actionId, kind: 'data',
        binding: { valueName: '任务标识', fromPointer: '/data/taskId', toPointer: '/taskId' },
      })) : [],
    }
  })
  const entry = {
    ...createInterface(), softwareRepositoryName: '标注任务服务', name: '更新任务并保留历史作业',
    method: 'PUT', fullPath: '/api/annotation-manager/tasks/{taskId}/configuration/keep-jobs',
    requestSummary: { bodyType: 'json', query: [], fields: ['taskId', 'autoAnnotation', 'annotationOptions'] },
    responseSummary: { status: 200, fields: ['taskId', 'configurationRevision'] },
    description: '更新任务配置并保留已创建作业的配置快照。',
  }
  return matchRun({
    scenarios,
    coverageToken: 'partial-token',
    eligibleScenarioIds: ['scenario-3'],
    repositoryReviews: { 'scenario-3': 'partial-token' },
    repositories: [{ softwareRepositoryId: 'repo-order', name: entry.softwareRepositoryName, status: 'complete' },
      { name: '阶段产物服务', status: 'binding_stale' }],
    catalog: [entry],
    evidence: [{ ...observed, locator: '合成需求 §1', quote: longPrecondition }],
    coverageGaps: [{ ...missing, detail: '需要补录标注配置版本字段，并复核关闭开关后的历史作业快照。' }],
    selections: { 'action-1-1': selectCreate(), 'action-2-1': selectCreate(), 'action-3-1': selectCreate() },
    actionMatches: scenarios.flatMap(scenario => scenario.actions.map(item => ({
      actionId: item.actionId,
      matchStatus: item.actionId === 'action-1-4' ? 'unmatched' : 'needs_choice',
      assessments: item.actionId === 'action-1-4' ? [] : [{
        candidateRef: { interfaceId: entry.interfaceId, recordVersion: entry.recordVersion },
        fit: 'semantic', evidenceIds: [observed.evidenceId], differences: [{
          dimension: 'request', fieldPath: 'annotationOptions', judgment: 'supports',
          note: '配置包含四个二级标注选项，接口分支对已创建作业采取保留策略。',
        }],
      }],
      unresolved: item.actionId === missing.actionId ? [missing] : [],
    }))),
  })
}
