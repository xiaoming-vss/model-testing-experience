import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { MemoryRouter } from 'react-router-dom'
import { canNavigateAway } from '@/shared/utils/unsavedChanges'
import { TestThemeProvider } from '@/test/TestThemeProvider'
import type { DependencyGraph } from '../api/apiDependency.contract'
import type { ConfigContinuation, InterfaceConfig, InterfaceConfigCandidate, InterfaceConfigCurrent, InterfaceConfigItem, InterfaceConfigMatchReport } from '../api/interfaceConfig.api'
import { configCurrentKey, configDetailKey } from '../hooks/useInterfaceConfig'
import noGraphSnapshot from './__fixtures__/interface-config-no-graph.json'
import { InterfaceConfigWorkspace } from './InterfaceConfigWorkspace'

vi.mock('@/domain/projects/hooks/useProjectAccess', () => ({ useProjectAccess: () => ({ can: (action: string) => action === 'write' ? allowWrite : action === 'execute' ? allowExecute : true }) }))
vi.mock('./ApiDependencyCanvas', () => ({
  ApiDependencyCanvas: ({ scenario, label, locate, onSelect }: {
    scenario: {
      steps: { stepId: string; interfaceId: string }[]
      dependencies: { dependencyId: string; fromStepId: string; toStepId: string; kind: string }[]
    }
    label: (id: string) => { title: string }
    locate?: { id: string }
    onSelect: (selection: { type: 'step' | 'edge'; id: string }) => void
  }) => <div>
    {scenario.steps.map(step => <button type="button" key={step.stepId} data-located={locate?.id === step.stepId ? step.stepId : undefined}
      onClick={() => onSelect({ type: 'step', id: step.stepId })}>{label(step.interfaceId).title}</button>)}
    {scenario.dependencies.map(edge => <button type="button" key={edge.dependencyId}
      onClick={() => onSelect({ type: 'edge', id: JSON.stringify([edge.fromStepId, edge.toStepId]) })}>
      连线 {edge.kind}
    </button>)}
  </div>,
}))

vi.mock('./ApiInterfaceSelector', () => ({
  ApiInterfaceSelector: ({ onChange, onSelectionRows, autoFocus }: {
    onChange?: (ids: string[]) => void
    onSelectionRows?: (rows: object[]) => void
    autoFocus: boolean
  }) => <button autoFocus={autoFocus} onClick={() => onSelectionRows
    ? onSelectionRows([{ interfaceId: 'b', name: '订单明细', method: 'GET', path: '/orders/b',
      softwareRepositoryId: 'repo', softwareRepositoryName: '订单服务', description: '', tags: [], requirements: [], sourceType: 'manual' }])
    : onChange?.(['b'])}>选择订单明细</button>,
}))

const row: InterfaceConfigItem = {
  interfaceId: 'a', name: '退货申请', method: 'GET', path: '/returns',
  source: 'automatic', availability: 'available',
}
const manual: InterfaceConfigItem = { ...row, interfaceId: 'b', name: '订单明细', source: 'manual' }

function listing(items: InterfaceConfigItem[]) {
  return { schemaVersion: 'api_interface_config/1.0' as const, items, interfaceIds: items.map(item => item.interfaceId) }
}

/** Write receipt: the narrowed identity and version the client re-reads the detail from. */
function savedReceipt(item: InterfaceConfigCandidate, replayed = false) {
  return { candidateId: item.candidateId, candidateToken: item.candidateToken, snapshotId: item.snapshotId,
    currentAttemptId: item.currentAttemptId, replayed }
}

function makeCandidate(items = [row]): InterfaceConfigCandidate {
  return {
    candidateId: 'version-2', snapshotId: 'snapshot', candidateToken: 'candidate-token', currentAttemptId: 'candidate-attempt',
    derivedFromCandidateId: null, disposition: 'available', generationMode: 'current', frozenAt: null,
    createdBy: 'user', createdAt: '', isCurrent: false, content: '{}', format: 'json', editable: true,
    interfaceConfig: { ...listing(items), graph: { schemaVersion: 'api_dependency_graph/1.0', scenarios: [] } },
  }
}

let slot: InterfaceConfigCurrent
let currentReply: (() => Response | Promise<Response>) | undefined
let scenarioFailure: { action: 'preview' | 'import'; status: number; reason?: string } | undefined
let allowWrite: boolean
let allowExecute: boolean
let candidate: InterfaceConfigCandidate | null
let extraCandidate: InterfaceConfigCandidate | null
let adoptedCandidates: Map<string, InterfaceConfigCandidate>
let attempt: object | null
let continuation: ConfigContinuation | null
let latestAttempt: object | null | undefined
let failEdit: boolean
let failDerive: boolean
let failedEditReplacement: InterfaceConfigCandidate | undefined
let adoptedDetailReply: (() => Promise<Response>) | undefined
let adoptedDeriveReply: (() => Promise<Response>) | undefined
let failTransport: boolean
let legacyRunning: boolean
let calls: { path: string; method: string; body: Record<string, unknown> }[]
const onOpenExtraction = vi.fn()
const prefix = '/v1/requirements/req/generation/api/stages/interface_config'
const extractRun = '/v1/requirements/req/generation/api/stages/interface_extract/candidate-run'
let extractReply: ((body: Record<string, unknown>) => Response) | undefined
const chooseConnection = vi.fn(async () => 'model')
const ok = (data: unknown, status = 200) => new Response(JSON.stringify({ code: status >= 400 ? status : 0, message: 'test', data }), { status })

beforeEach(() => {
  allowWrite = true
  allowExecute = true
  currentReply = undefined
  adoptedDetailReply = undefined
  adoptedDeriveReply = undefined
  failedEditReplacement = undefined
  scenarioFailure = undefined
  slot = { stage: 'interface_config', currentToken: 'slot-token', candidateId: null, content: null, format: null, invalidatedAt: null,
    invalidatedReason: null, active: false, capabilities: { unifiedEnabled: true, matchEnabled: true } }
  adoptedCandidates = new Map()
  candidate = null; extraCandidate = null; attempt = null; continuation = null; latestAttempt = undefined; extractReply = undefined; failEdit = false; failDerive = false; failTransport = false; legacyRunning = false; calls = []
  vi.stubGlobal('fetch', vi.fn(async (input: string, init: RequestInit = {}) => {
    const method = init.method ?? 'GET'
    const path = input.replace(prefix, '')
    const body = init.body ? JSON.parse(String(init.body)) as Record<string, unknown> : {}
    calls.push({ path, body, method })
    if (path === '/current') return currentReply?.() ?? ok(slot)
    if (path === extractRun && extractReply) return extractReply(body)
    if (path.startsWith('/continuation')) return ok({ continuation })
    if (path.startsWith('/candidates?')) {
      const items = [candidate, extraCandidate].filter((item): item is InterfaceConfigCandidate => Boolean(item))
      return ok({ items: items.map(item => ({ ...item, interfaceCount: item.interfaceConfig.items.length })), total: items.length })
    }
    if (path === '/attempts/latest') return ok({ attempt: latestAttempt === undefined ? attempt : latestAttempt })
    if (path.startsWith('/attempts/')) return ok({ attempt })
    if (path === '/candidate-run') {
      if (failTransport) { failTransport = false; throw new TypeError('fetch failed') }
      if (legacyRunning) return ok({ reason: 'stage_active', legacyMatchRunId: 'legacy-run' }, 409)
      candidate = makeCandidate()
      attempt = { attemptId: 'run-2', status: 'succeeded', candidateId: candidate.candidateId }
      return ok({ requestId: body.requestId, attemptId: 'run-2', status: 'queued', replayed: false }, 202)
    }
    if (path === '/candidates/version-2' && method === 'PATCH') {
      if (failEdit) {
        failEdit = false
        candidate = failedEditReplacement ?? { ...makeCandidate(), candidateToken: 'new-token' }
        return ok({ reason: 'concurrent_change' }, 409)
      }
      const removed = new Set((body.removeInterfaceIds as string[] | undefined) ?? [])
      let items = (candidate?.interfaceConfig.items ?? [row, manual]).filter(item => !removed.has(item.interfaceId))
      for (const id of (body.addInterfaceIds as string[] | undefined) ?? []) {
        if (!items.some(item => item.interfaceId === id)) items = [...items, id === 'b' ? manual : row]
      }
      candidate = {
        ...(candidate ?? makeCandidate(items)),
        candidateToken: body.graph ? 'saved-token' : 'edited-token',
        interfaceConfig: {
          ...(candidate?.interfaceConfig ?? listing(items)), items, interfaceIds: items.map(item => item.interfaceId),
          graph: (body.graph as DependencyGraph | undefined) ?? candidate?.interfaceConfig.graph,
        },
      }
      return ok(savedReceipt(candidate))
    }
    if (path === '/candidates/version-2') return ok(candidate)
    if (path === '/candidates/candidate-b') return ok(extraCandidate)
    if (path === '/candidates/adopted-v1/derive' && method === 'POST' && adoptedDeriveReply) return adoptedDeriveReply()
    const adoptedId = path.split('/')[2]
    const adoptedCandidate = adoptedCandidates.get(adoptedId)
    if (adoptedCandidate && method === 'GET') return ok(adoptedCandidate)
    if (adoptedCandidate && path.endsWith('/derive') && method === 'POST') {
      candidate = makeCandidate()
      candidate.interfaceConfig.graph = body.graph as DependencyGraph
      return ok(savedReceipt(candidate))
    }
    if (path === '/candidates/adopted-v1' && method === 'GET') return adoptedDetailReply?.() ?? ok({
      ...makeCandidate(), candidateId: 'adopted-v1', editable: false, frozenAt: '2026-12-06T00:00:00Z',
    })
    if (path === '/candidates/adopted-v1/derive' && method === 'POST') {
      if (failDerive) {
        failDerive = false
        return ok({ reason: 'concurrent_change' }, 409)
      }
      candidate = makeCandidate([row])
      return ok({ candidateId: candidate.candidateId })
    }
    if (path === '/candidates' && method === 'POST') {
      candidate = makeCandidate([row, manual])
      return ok(savedReceipt(candidate), 201)
    }
    if (path === '/adoption/check') return ok({ canAdopt: true, blockingSources: [] })
    if (path === '/adoption') {
      slot = { ...slot, candidateId: 'version-2', currentToken: 'adopted', interfaceConfig: candidate?.interfaceConfig }
      if (body.continueAfter) continuation = { candidateId: 'version-2', snapshotId: 'snapshot', contentToken: 'adopted', attemptId: 'extract-attempt' }
      return ok({ requestId: body.requestId, candidateId: 'version-2', contentToken: 'adopted', replayed: false,
        continuationAttemptId: body.continueAfter ? 'extract-attempt' : null })
    }
    if (scenarioFailure && path === `/scenario-collection/${scenarioFailure.action}`) {
      const { status, reason } = scenarioFailure
      scenarioFailure = undefined
      return ok({ reason }, status)
    }
    if (path === '/scenario-collection/preview') return ok({ ...body, title: '场景示例', inputs: [],
      items: [{ stepId: 'detail', interfaceId: 'a', name: '查询详情', request: { method: 'GET', url: '/demo' },
        step: { stepId: 'detail', interfaceId: 'a', recordVersion: 3, definitionDigest: 'captured-digest', source: 'automatic', evidenceRefs: ['fixture-source'] },
        bindings: [{ name: 'scenario-id', target: ['path', 'id'], valueType: 'integer', external: false }], extractRules: [], assertRules: [] }] })
    if (path === '/scenario-collection/import') return ok({ collectionId: 'api-collection', importedCaseCount: 1, replayed: false })
    throw new Error(`Unexpected request ${method} ${input}`)
  }))
})

afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.clearAllMocks() })

function mount(client = new QueryClient({ defaultOptions: { queries: { retry: false } } })) {
  const body = document.createElement('div'); const footer = document.createElement('div')
  document.body.append(body, footer)
  const result = render(<TestThemeProvider><QueryClientProvider client={client}><MemoryRouter>
    <InterfaceConfigWorkspace open projectId="project" requirementId="req" actorId="actor" onClose={() => undefined}
      chooseConnection={chooseConnection} onOpenExtraction={onOpenExtraction} inspectorContainer={body} inspectorActionContainer={footer} />
  </MemoryRouter></QueryClientProvider></TestThemeProvider>)
  return { client, close: () => { result.unmount(); body.remove(); footer.remove() } }
}

const click = (name: string) => fireEvent.click(screen.getByRole('button', { name }))
const writes = (path: string) => calls.filter(call => call.path === path && call.method !== 'GET')

it('saves a scenario draft with candidate guards and uses the adopted identity for preview and import', async () => {
  slot.capabilities!.dependencyGraphEnabled = true
  candidate = makeCandidate()
  const { close } = mount()
  fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))
  fireEvent.click(await screen.findByRole('button', { name: '添加场景' }))
  fireEvent.change(screen.getByLabelText('场景名称'), { target: { value: '场景示例' } })
  fireEvent.click(within(screen.getByRole('dialog', { name: '添加场景' })).getByRole('button', { name: '添加场景' }))
  expect(screen.getByRole('button', { name: '采用' })).toBeDisabled()
  click('保存草稿')
  await waitFor(() => expect(screen.queryByRole('button', { name: '放弃草稿' })).not.toBeInTheDocument())
  expect(writes('/candidates/version-2')[0].body).toMatchObject({ expectedCandidateToken: 'candidate-token',
    expectedAttemptId: 'candidate-attempt', graph: { scenarios: [{ title: '场景示例', targetStepId: null }] } })
  const scenarioId = candidate?.interfaceConfig.graph?.scenarios[0].scenarioId
  candidate!.interfaceConfig.validation = { scenarios: [{ scenarioId: scenarioId!, status: 'ready', executionOrder: ['detail'], gaps: [] }] }
  click('采用')
  fireEvent.click(await screen.findByRole('button', { name: '生成场景预览' }))
  await screen.findByText('查询详情')
  expect(screen.getByText(/定义版本 3/)).toBeInTheDocument()
  expect(screen.getByText('/path/id')).toBeInTheDocument()
  expect(screen.getByText(/integer · 上游响应/)).toBeInTheDocument()
  click('导入为 API 集合')
  expect(await screen.findByRole('link', { name: '查看 API 集合' })).toHaveAttribute('href', '/api-automation/collections/api-collection')
  expect(writes('/scenario-collection/preview')[0].body).toEqual({ candidateId: 'version-2', contentToken: 'adopted', scenarioId, requireCurrent: true })
  expect(writes('/scenario-collection/import')[0].body).toMatchObject({ candidateId: 'version-2', contentToken: 'adopted', scenarioId, requireCurrent: true, name: '场景示例' })
  close()
})

it('locates incomplete data and state edges, guards unapplied fields, and saves only valid field values', async () => {
  slot.capabilities!.dependencyGraphEnabled = true
  candidate = makeCandidate()
  const baseStep = { interfaceId: 'a', source: 'manual' as const, evidenceRefs: [] }
  const baseEdge = { fromStepId: 'create', toStepId: 'detail', source: 'manual' as const, evidenceRefs: [] }
  const businessReviews = [{ stepId: 'detail', constraintId: 'external-fixture', definitionDigest: 'digest', note: '人工依据' }]
  candidate.interfaceConfig.graph = { schemaVersion: 'api_dependency_graph/1.0', scenarios: [{
    scenarioId: 'gaps', title: '缺口校验', targetStepId: 'detail',
    steps: [{ ...baseStep, stepId: 'create' }, { ...baseStep, stepId: 'detail' }], inputs: [], businessReviews,
    dependencies: [{ ...baseEdge, dependencyId: 'data', kind: 'data', binding: null },
      { ...baseEdge, dependencyId: 'state', kind: 'state', condition: null }],
  }] }
  candidate.interfaceConfig.validation = { scenarios: [{ scenarioId: 'gaps', status: 'incomplete', executionOrder: [],
    gaps: [{ code: 'missing_binding', detail: '缺少绑定', dependencyId: 'data' }, { code: 'missing_input', detail: '缺少输入', stepId: 'detail' }] }] }
  const { close } = mount()
  fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))
  fireEvent.click(await screen.findByRole('button', { name: '连线 data' }))
  expect(screen.getByText('尚无字段绑定')).toBeVisible()
  expect(screen.getByText('尚无状态条件')).toBeVisible()
  click('编辑字段绑定')
  fireEvent.change(screen.getByLabelText('响应字段指针'), { target: { value: '/data/id' } })
  const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
  try {
    click('查看当前内容')
    expect(confirm).toHaveBeenCalledTimes(1)
    fireEvent.click(screen.getAllByRole('button', { name: '退货申请' })[0])
    expect(confirm).toHaveBeenCalledTimes(2)
    expect(canNavigateAway()).toBe(false)
    expect(screen.getByLabelText('响应字段指针')).toHaveValue('/data/id')
    fireEvent.change(screen.getByLabelText('目标请求字段'), { target: { value: '/path/id' } })
    click('应用关系')
    await screen.findByText('/path/id')
    click('编辑状态前置')
    fireEvent.change(screen.getByLabelText('响应状态指针'), { target: { value: '/data/status' } })
    fireEvent.change(screen.getByLabelText('期望值（JSON）'), { target: { value: 'null' } })
    click('应用关系')
    expect(await screen.findByText('请输入 JSON 字符串、有限数字或布尔值。')).toBeVisible()
    expect(screen.getByRole('button', { name: '保存草稿' })).toBeDisabled()
    fireEvent.change(screen.getByLabelText('期望值（JSON）'), { target: { value: '"READY"' } })
    click('应用关系')
    await screen.findByText('/data/status = "READY"')
    click('保存草稿')
    await waitFor(() => expect(writes('/candidates/version-2')[0].body).toMatchObject({ graph: { scenarios: [{
      businessReviews, dependencies: expect.arrayContaining([
        expect.objectContaining({ dependencyId: 'data', binding: { fromPointer: '/data/id', toPointer: '/path/id' } }),
        expect.objectContaining({ dependencyId: 'state', condition: { pointer: '/data/status', equals: 'READY' } }),
      ]),
    }] } }))
  } finally { confirm.mockRestore(); close() }
})

it('uses only the selected candidate’s confirmed historical adoption identity for preview', async () => {
  slot.candidateId = 'adopted-v1'
  slot.currentToken = 'new-current-token'
  candidate = { ...makeCandidate(), adoptedSource: { candidateId: 'version-2', contentToken: 'historical-token' } }
  candidate.interfaceConfig.graph = { schemaVersion: 'api_dependency_graph/1.0', scenarios: [{
    scenarioId: 'historical', title: '历史场景', targetStepId: 'detail', steps: [], inputs: [], dependencies: [],
  }] }
  candidate.interfaceConfig.validation = { scenarios: [{ scenarioId: 'historical', status: 'ready', executionOrder: [], gaps: [] }] }
  const { close } = mount()
  fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))
  fireEvent.click(await screen.findByRole('button', { name: '生成场景预览' }))
  await screen.findByText('查询详情')
  expect(writes('/scenario-collection/preview')[0].body).toEqual({
    candidateId: 'version-2', contentToken: 'historical-token', scenarioId: 'historical',
  })
  close()
})

it.each(['editable', 'read-only', 'stale'])('limits revoking stale business evidence to the reported scenario, step and constraint (%s)', async mode => {
  slot.capabilities!.dependencyGraphEnabled = true
  allowWrite = mode !== 'read-only'
  candidate = makeCandidate()
  const note = { stepId: 'detail', constraintId: 'requires-ready', definitionDigest: 'digest', note: '旧就绪说明' }
  const otherNotes = [{ ...note, stepId: 'create', note: '另一接口的说明' }, { ...note, constraintId: 'approved', note: '同接口的审批说明' }]
  const baseScenario: DependencyGraph['scenarios'][number] = {
    scenarioId: 'current-scene', title: '切片', targetStepId: 'detail', inputs: [], businessReviews: [note, ...otherNotes],
    steps: ['create', 'detail'].map(stepId => ({ stepId, interfaceId: 'a', source: 'manual', evidenceRefs: [] })),
    dependencies: [{ dependencyId: 'state', fromStepId: 'create', toStepId: 'detail', kind: 'state', source: 'manual', evidenceRefs: [], condition: null }],
  }
  const another = { ...baseScenario, scenarioId: 'another-scene', title: '审批', businessReviews: [note] }
  candidate.interfaceConfig.graph = { schemaVersion: 'api_dependency_graph/1.0', scenarios: [baseScenario, another] }
  const gap = { stepId: 'detail', constraintId: note.constraintId }
  candidate.interfaceConfig.validation = { scenarios: [{ scenarioId: baseScenario.scenarioId, status: 'incomplete', executionOrder: [], gaps: [
    { ...gap, code: 'invalid_business_review', detail: '人工说明已失效' },
    { ...gap, code: 'missing_state_condition', dependencyId: 'state', detail: '请填写状态条件' },
    { ...gap, code: 'unverified_business_precondition', detail: '任务须达到 READY', verificationMode: 'runtime_state' },
  ] }] }
  const { client, close } = mount()
  fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))
  fireEvent.click((await screen.findAllByRole('button', { name: '退货申请' }))[1])
  expect(await screen.findByText('旧就绪说明')).toBeVisible()
  expect(screen.getByText('requires-ready')).toBeVisible()
  expect(screen.queryByRole('button', { name: '生成场景预览' })).not.toBeInTheDocument()
  if (!allowWrite) {
    expect(screen.queryByRole('button', { name: '撤销人工说明 requires-ready' })).not.toBeInTheDocument()
    close()
    return
  }
  if (mode === 'stale') {
    fireEvent.click(screen.getAllByRole('button', { name: '退货申请' })[0])
    click('设为场景目标')
    fireEvent.click(screen.getAllByRole('button', { name: '退货申请' })[1])
    candidate = { ...candidate, candidateToken: 'newer-token' }
    await act(() => client.invalidateQueries({ queryKey: ['interfaceConfig', 'req'] }))
    await screen.findByText('候选版本已更新，请放弃旧草稿并在最新版本复核。')
    expect(screen.getByRole('button', { name: '保存草稿' })).toBeDisabled()
    click('放弃草稿')
    expect(screen.getByRole('button', { name: '撤销人工说明 requires-ready' })).toBeEnabled()
  } else {
    click('撤销人工说明 requires-ready')
    expect(screen.queryByText('旧就绪说明')).not.toBeInTheDocument()
    expect(screen.getByText('同接口的审批说明')).toBeVisible()
    expect(writes('/candidates/version-2')).toHaveLength(0)
    click('连线 state')
    click('编辑状态前置')
    fireEvent.change(screen.getByLabelText('响应状态指针'), { target: { value: '/metadata/status' } })
    fireEvent.change(screen.getByLabelText('期望值（JSON）'), { target: { value: '"READY"' } })
    fireEvent.mouseDown(screen.getByRole('combobox', { name: '关联前置缺口' }))
    const condition = await screen.findByText('任务须达到 READY · requires-ready')
    fireEvent.click(condition)
    click('应用关系')
    await screen.findByText('/metadata/status = "READY"')
    click('保存草稿')
    await waitFor(() => expect(writes('/candidates/version-2')).toHaveLength(1))
    expect(writes('/candidates/version-2')[0].body).toMatchObject({ expectedCandidateToken: 'candidate-token', graph: { scenarios: [
      { businessReviews: otherNotes, dependencies: [{ condition: { constraintId: note.constraintId, pointer: '/metadata/status', equals: 'READY' } }] },
      another,
    ] } })
  }
  close()
})

function fixtureAdoption(id: string, pointer?: string, token = `edit-${id}`) {
  const config = { ...makeCandidate(), candidateId: id, currentAttemptId: `attempt-${id}`, candidateToken: token, editable: false }
  config.interfaceConfig.graph = { schemaVersion: 'api_dependency_graph/1.0', scenarios: [{
    scenarioId: 'same-scene', title: '同一场景', targetStepId: 'detail', inputs: [],
    steps: ['create', 'detail'].map(stepId => ({ stepId, interfaceId: 'a', source: 'manual', evidenceRefs: [] })),
    dependencies: pointer ? [{ dependencyId: 'same-edge', fromStepId: 'create', toStepId: 'detail', kind: 'data', source: 'manual',
      evidenceRefs: [], binding: { fromPointer: pointer, toPointer: '/path/id' } }] : [],
  }] }
  config.interfaceConfig.validation = { scenarios: [{ scenarioId: 'same-scene', status: 'incomplete', executionOrder: [], gaps: [
    pointer ? { code: 'fixture', detail: '定位测试', dependencyId: 'same-edge' } : { code: 'missing_input', detail: '缺少输入', stepId: 'detail' },
  ] }] }
  adoptedCandidates.set(id, config)
  slot = { ...slot, candidateId: id, currentToken: `adopted-${id}`, interfaceConfig: config.interfaceConfig }
}

function readyAdoption(id: string) {
  fixtureAdoption(id, '/metadata/id')
  const config = adoptedCandidates.get(id)!
  config.interfaceConfig.validation = { scenarios: [{ scenarioId: 'same-scene', status: 'ready', executionOrder: ['create', 'detail'], gaps: [] }] }
  return config
}

it.each(['stale-current', 'same-candidate-old-token', 'failed-read', 'superseded'])(
  'withholds current scenario operations until adoption is reconciled after %s', async mode => {
    slot.capabilities!.dependencyGraphEnabled = true
    const next = readyAdoption('version-2')
    candidate = { ...next, editable: true }
    readyAdoption('previous')
    const previous = slot
    const { close } = mount()
    await screen.findByRole('button', { name: '生成场景预览' })
    fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))
    await screen.findByRole('button', { name: '采用' })
    let release!: (response: Response) => void
    currentReply = () => new Promise(resolve => { release = resolve })
    click('采用')
    await screen.findByText('已采用，正在同步当前版本')
    expect(within(screen.getByRole('region', { name: '当前查看' })).getByText('version-')).toBeVisible()
    expect(screen.queryByRole('button', { name: '生成场景预览' })).not.toBeInTheDocument()
    const old = mode === 'same-candidate-old-token' ? { ...slot, currentToken: 'other-adoption-token' } : previous
    await act(() => release(mode === 'failed-read' ? ok(null, 503) : ok(old)))
    await screen.findByText('当前采用版本尚未同步')
    expect(screen.queryByRole('button', { name: '生成场景预览' })).not.toBeInTheDocument()
    expect(writes('/scenario-collection/preview')).toHaveLength(0)
    expect(writes('/scenario-collection/import')).toHaveLength(0)
    if (mode === 'superseded') readyAdoption('external-version')
    currentReply = undefined
    click('重试读取当前版本')
    fireEvent.click(await screen.findByRole('button', { name: '生成场景预览' }))
    await screen.findByText('查询详情')
    click('导入为 API 集合')
    await screen.findByRole('link', { name: '查看 API 集合' })
    const expected = { candidateId: slot.candidateId, contentToken: slot.currentToken, scenarioId: 'same-scene', requireCurrent: true }
    expect(writes('/scenario-collection/preview').map(request => request.body)).toEqual([expected])
    expect(writes('/scenario-collection/import')).toHaveLength(1)
    expect(writes('/scenario-collection/import')[0].body).toMatchObject(expected)
    close()
  },
)

it('invalidates an open current preview on content-token change, even before React removes its import action', async () => {
  slot.capabilities!.dependencyGraphEnabled = true
  readyAdoption('same-id')
  const { client, close } = mount()
  const oldPreview = await screen.findByRole('button', { name: '生成场景预览' })
  fireEvent.click(oldPreview)
  await screen.findByText('查询详情')
  const oldImport = screen.getByRole('button', { name: '导入为 API 集合' })
  await act(async () => {
    slot = { ...slot, currentToken: 'new-content-token' }
    client.setQueryData(['interfaceConfig', 'req', 'current'], slot)
    fireEvent.click(oldImport)
  })
  expect(writes('/scenario-collection/import')).toHaveLength(0)
  await waitFor(() => expect(oldPreview).not.toBeInTheDocument())
  expect(screen.queryByRole('dialog', { name: '场景集合预览' })).not.toBeInTheDocument()
  click('生成场景预览')
  await screen.findByText('查询详情')
  expect(writes('/scenario-collection/preview')[1].body).toMatchObject({ candidateId: 'same-id', contentToken: 'new-content-token' })
  close()
})

it.each(['import', 'import retry', 'preview retry'] as const)('blocks %s in an existing current dialog until the current read succeeds', async action => {
  slot.capabilities!.dependencyGraphEnabled = true
  readyAdoption('older')
  const { client, close } = mount()
  if (action === 'preview retry') scenarioFailure = { action: 'preview', status: 503 }
  fireEvent.click(await screen.findByRole('button', { name: '生成场景预览' }))
  if (action === 'import retry') {
    scenarioFailure = { action: 'import', status: 503 }
    fireEvent.click(await screen.findByRole('button', { name: '导入为 API 集合' }))
  }
  const button = await screen.findByRole('button', { name: action === 'import' ? '导入为 API 集合' : action === 'import retry' ? '重试导入' : '重试预览' })
  const name = action === 'preview retry' ? undefined : screen.getByLabelText('集合名称')
  const beforeImport = action === 'import retry' ? 1 : 0
  const key = ['interfaceConfig', 'req', 'current']
  let release!: (response: Response) => void
  currentReply = () => new Promise(resolve => { release = resolve })
  act(() => {
    void client.refetchQueries({ queryKey: key, exact: true })
    fireEvent.click(button)
    if (name) fireEvent.keyDown(name, { key: 'Enter', code: 'Enter', keyCode: 13 })
  })
  await screen.findByText('正在确认当前采用版本，场景操作已暂停。')
  expect(button).toBeDisabled()
  fireEvent.click(button)
  expect(writes('/scenario-collection/import')).toHaveLength(beforeImport)
  expect(writes('/scenario-collection/preview')).toHaveLength(1)
  await act(() => release(ok(null, 503)))
  await waitFor(() => expect(screen.queryByRole('dialog', { name: '场景集合预览' })).not.toBeInTheDocument())
  expect(writes('/scenario-collection/import')).toHaveLength(beforeImport)
  readyAdoption('newer')
  currentReply = undefined
  click('重试读取')
  fireEvent.click(await screen.findByRole('button', { name: '生成场景预览' }))
  await screen.findByText('查询详情')
  click('导入为 API 集合')
  await screen.findByRole('link', { name: '查看 API 集合' })
  const source = { candidateId: 'newer', contentToken: 'adopted-newer', requireCurrent: true }
  expect(writes('/scenario-collection/preview')[1].body).toMatchObject(source)
  expect(writes('/scenario-collection/import')[beforeImport].body).toMatchObject(source)
  close()
})

it.each(['preview', 'import'] as const)('refreshes on guarded %s conflict and retires the old dialog', async action => {
  slot.capabilities!.dependencyGraphEnabled = true
  readyAdoption('older')
  const { close } = mount()
  const preview = await screen.findByRole('button', { name: '生成场景预览' })
  if (action === 'import') {
    fireEvent.click(preview)
    await screen.findByText('查询详情')
  }
  const reads = () => calls.filter(request => request.path === '/current').length
  const before = reads()
  const previous = slot
  scenarioFailure = { action, status: 409, reason: 'concurrent_change' }
  readyAdoption('newer')
  currentReply = () => ok(previous)
  click(action === 'import' ? '导入为 API 集合' : '生成场景预览')
  expect(await screen.findByText('当前采用版本已更新，请重新打开场景预览。')).toBeVisible()
  await waitFor(() => expect(reads()).toBeGreaterThan(before))
  expect(screen.queryByRole('dialog', { name: '场景集合预览' })).not.toBeInTheDocument()
  expect(preview).toBeDisabled()
  expect(writes(`/scenario-collection/${action}`)[0].body).toMatchObject({ candidateId: 'older', contentToken: 'adopted-older', requireCurrent: true })
  currentReply = undefined
  click('重试读取当前版本')
  await waitFor(() => expect(preview).not.toBeInTheDocument())
  fireEvent.click(await screen.findByRole('button', { name: '生成场景预览' }))
  await screen.findByText('查询详情')
  expect(writes('/scenario-collection/preview').at(-1)?.body).toMatchObject({ candidateId: 'newer', contentToken: 'adopted-newer', requireCurrent: true })
  close()
})

it.each(['same-edge', 'missing-edge', 'same-id-new-token', 'same-id-missing-edge'])('preserves an open field form across a %s current refresh and writes only the reviewed version', async mode => {
  slot.capabilities!.dependencyGraphEnabled = true
  fixtureAdoption('first', '/metadata/id')
  const { client, close } = mount()
  fireEvent.click(await screen.findByRole('button', { name: '连线 data' }))
  fireEvent.click(await screen.findByRole('button', { name: '编辑字段绑定' }))
  const field = screen.getByLabelText('响应字段指针')
  const id = mode.startsWith('same-id-') ? 'first' : 'second'
  const pointer = mode.endsWith('missing-edge') ? undefined : '/metadata/status'
  const token = mode === 'same-id-missing-edge' ? 'edit-first' : 'fresh-edit-token'
  if (pointer === undefined) fireEvent.change(field, { target: { value: '/metadata/unsaved-before-refresh' } })
  fixtureAdoption(id, pointer, token)
  await act(() => client.invalidateQueries({ queryKey: ['interfaceConfig', 'req'] }))
  await screen.findByText('依赖图版本或所选关系已更新')
  expect(field).toHaveValue(pointer === undefined ? '/metadata/unsaved-before-refresh' : '/metadata/id')
  fireEvent.change(field, { target: { value: '/metadata/local-text' } })
  expect(field).toHaveValue('/metadata/local-text')
  expect(screen.getByRole('button', { name: '应用关系' })).toBeDisabled()
  expect(screen.getByRole('button', { name: '保存草稿' })).toBeDisabled()
  click('应用关系')
  click('保存草稿')
  expect(writes('/candidates/first/derive')).toHaveLength(0)
  expect(writes('/candidates/second/derive')).toHaveLength(0)
  click('放弃字段修改')
  expect(field).not.toBeInTheDocument()
  if (pointer) {
    fireEvent.click(await screen.findByRole('button', { name: '编辑字段绑定' }))
    expect(screen.getByLabelText('响应字段指针')).toHaveValue(pointer)
    fireEvent.change(screen.getByLabelText('响应字段指针'), { target: { value: '/metadata/reviewed' } })
    click('应用关系')
  } else {
    fireEvent.click(screen.getAllByRole('button', { name: '退货申请' })[1])
    fireEvent.click(await screen.findByRole('button', { name: '添加场景输入' }))
    fireEvent.change(screen.getByLabelText('输入变量名'), { target: { value: 'existing_id' } })
    fireEvent.change(screen.getByLabelText('目标请求字段'), { target: { value: '/path/id' } })
    click('应用输入')
  }
  await waitFor(() => expect(screen.getByRole('button', { name: '保存草稿' })).toBeEnabled())
  click('保存草稿')
  await waitFor(() => expect(writes(`/candidates/${id}/derive`)).toHaveLength(1))
  const [write] = writes(`/candidates/${id}/derive`)
  expect(write.body).toMatchObject({ expectedCandidateToken: token, expectedAttemptId: `attempt-${id}` })
  expect(JSON.stringify(write.body.graph)).not.toContain('local-text')
  close()
})

it('generates one candidate, preserves the current list, and only runs extraction after explicit adoption and continuation', async () => {
  slot.legacySeed = { kind: 'manual_task', taskId: 'legacy-task', seedToken: 'legacy-token', interfaceCount: 1, interfaceConfig: listing([manual]) }
  slot.capabilities!.dependencyGraphEnabled = true
  const { close } = mount()
  await screen.findByText('历史选择')
  click('开始生成')
  await screen.findByRole('button', { name: /候选 version-/ })
  expect(writes('/candidate-run')[0].body).toMatchObject({ base: { kind: 'legacy', legacySource: { kind: 'manual_task', taskId: 'legacy-task', expectedSeedToken: 'legacy-token' } } })
  const currentView = screen.getByRole('region', { name: '当前查看' })
  expect(within(currentView).getByText('候选', { exact: true })).toBeVisible()
  expect(screen.queryByText('历史选择')).not.toBeInTheDocument()
  expect(writes('/adoption')).toHaveLength(0)
  click('查看当前内容')
  expect(await screen.findByText('历史选择')).toBeVisible()
  fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))
  await screen.findByText('退货申请')
  click('添加场景')
  fireEvent.change(screen.getByLabelText('场景名称'), { target: { value: '补选场景' } })
  fireEvent.click(within(screen.getByRole('dialog', { name: '添加场景' })).getByRole('button', { name: '添加场景' }))
  click('添加接口')
  click('选择订单明细')
  click('添加到画布')
  expect(await screen.findByRole('button', { name: '订单明细' })).toBeVisible()
  click('保存草稿')
  await waitFor(() => expect(writes('/candidates/version-2')).toHaveLength(1))
  expect(writes('/candidates/version-2')[0].body).toMatchObject({ addInterfaceIds: ['b'] })
  click('更多操作')
  fireEvent.click(await screen.findByRole('menuitem', { name: '采用并生成下一阶段' }))
  await waitFor(() => expect(onOpenExtraction).toHaveBeenCalledWith({ attemptId: 'extract-attempt', confirmationId: null,
    configCandidateId: 'version-2', configSnapshotId: 'snapshot', currentToken: 'adopted' }))
  expect(writes('/adoption')[0].body).toMatchObject({ continueAfter: true, expectedCurrentToken: 'slot-token', connectionId: 'model' })
  expect(await screen.findByText('已采用，可查看本次提取')).toBeVisible()
  close()
})

it('reopens the last failed run, retries that attempt, and reuses an unconfirmed transport command', async () => {
  attempt = { attemptId: 'failed', status: 'failed', errorMessage: '匹配服务暂不可用' }
  failTransport = true
  const first = mount()
  await screen.findByText('匹配服务暂不可用')
  click('重试')
  await screen.findByText('上次请求的结果尚未确认')
  const original = writes('/candidate-run')[0].body
  expect(original).toMatchObject({ retryAttemptId: 'failed', connectionId: 'model' })
  first.close()
  const second = mount(first.client)
  click('重试上次请求')
  await screen.findByRole('button', { name: /候选 version-/ })
  expect(writes('/candidate-run')[1].body).toEqual(original)
  expect(writes('/adoption')).toHaveLength(0)
  second.close()
})

it('requires discarding a stale graph draft after a conflicting save', async () => {
  slot.capabilities!.dependencyGraphEnabled = true
  candidate = makeCandidate()
  failEdit = true
  const { close } = mount()
  fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))
  await screen.findByRole('button', { name: '添加场景' })
  click('添加场景')
  fireEvent.change(screen.getByLabelText('场景名称'), { target: { value: '冲突场景' } })
  fireEvent.click(within(screen.getByRole('dialog', { name: '添加场景' })).getByRole('button', { name: '添加场景' }))
  click('添加接口')
  click('选择订单明细')
  click('添加到画布')
  const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
  click('保存草稿')
  await screen.findByText('配置已被更新。已刷新最新版本，请复核后重试。')
  expect(canNavigateAway()).toBe(false)
  expect(window.dispatchEvent(new Event('beforeunload', { cancelable: true }))).toBe(false)
  expect(confirm).toHaveBeenCalledWith('接口配置有未保存的修改，确定放弃并离开吗？')
  await waitFor(() => expect(screen.getByRole('button', { name: '保存草稿' })).toBeDisabled())
  expect(writes('/candidates/version-2')).toHaveLength(1)
  click('放弃草稿')
  expect(canNavigateAway()).toBe(true)
  confirm.mockRestore()
  close()
})

it('shows empty-result warnings and resumes latest after an exact run finishes', async () => {
  attempt = { attemptId: 'empty', status: 'empty', warnings: ['repo_query_failed'] }
  const { client, close } = mount()
  expect(await screen.findByText('部分仓库或接口未能纳入匹配，请核对接口选集。')).toBeVisible()
  latestAttempt = null
  click('重试')
  await screen.findByRole('button', { name: /候选 version-/ })
  latestAttempt = { attemptId: 'started-elsewhere', status: 'running' }
  await act(() => client.invalidateQueries({ queryKey: ['interfaceConfig', 'req', 'attempt', 'latest'] }))
  expect(screen.getByRole('status', { name: '正在生成新候选' })).toBeVisible()
  expect(calls.some(call => call.path === '/attempts/run-2')).toBe(true)
  const listReads = () => calls.filter(call => call.path.startsWith('/candidates?')).length
  const beforeFinish = listReads()
  latestAttempt = { attemptId: 'started-elsewhere', status: 'succeeded', candidateId: 'external-candidate' }
  await act(() => client.invalidateQueries({ queryKey: ['interfaceConfig', 'req', 'attempt', 'latest'] }))
  await waitFor(() => expect(listReads()).toBeGreaterThan(beforeFinish))
  close()
})

it('shows the wait message for an active legacy match and can generate once it finishes', async () => {
  legacyRunning = true
  const { close } = mount()
  await screen.findByRole('button', { name: '开始生成' })
  click('开始生成')
  expect(await screen.findByText('已有匹配在运行，等待本次运行完成即可。')).toBeVisible()
  expect(screen.queryByRole('button', { name: '查看旧版匹配' })).not.toBeInTheDocument()
  await waitFor(() => expect(screen.getByRole('button', { name: '开始生成' })).toBeEnabled())
  legacyRunning = false
  click('开始生成')
  expect(await screen.findByRole('button', { name: /候选 version-/ })).toBeVisible()
  close()
})

it('derives from the adopted graph only when adding a step to the current version', async () => {
  slot = { ...slot, candidateId: 'adopted-v1', interfaceConfig: { ...listing([row]),
    graph: { schemaVersion: 'api_dependency_graph/1.0', scenarios: [{
      scenarioId: 'adopted-scene', title: '已采用场景', targetStepId: null, steps: [], dependencies: [], inputs: [],
    }] } } }
  slot.capabilities!.dependencyGraphEnabled = true
  const { close } = mount()
  expect(await screen.findByRole('button', { name: '添加接口' })).toBeVisible()
  expect(screen.queryByRole('button', { name: '编辑为新候选' })).not.toBeInTheDocument()
  click('添加接口')
  click('选择订单明细')
  click('取消补选')
  expect(writes('/candidates/adopted-v1/derive')).toHaveLength(0)
  click('添加接口')
  click('选择订单明细')
  click('添加到画布')
  expect(await screen.findByRole('button', { name: '订单明细' })).toBeVisible()
  click('保存草稿')
  await waitFor(() => expect(writes('/candidates/adopted-v1/derive')).toHaveLength(1))
  expect(writes('/candidates/adopted-v1/derive')[0].body).toMatchObject({ addInterfaceIds: ['b'] })
  expect(slot.interfaceConfig?.interfaceIds).toEqual(['a'])
  close()
})

it.each(['unavailable', 'not-queued', 'succeeded'])('keeps configuration mutations disabled with an adopted configuration and %s extraction', async state => {
  slot = { ...slot, candidateId: 'adopted-v1', capabilities: { unifiedEnabled: false, matchEnabled: false }, interfaceConfig: listing([manual]) }
  if (state !== 'unavailable') continuation = { candidateId: 'adopted-v1', contentToken: slot.currentToken, snapshotId: 'snapshot',
    attemptId: state === 'not-queued' ? null : 'extract-success', errorCode: state === 'not-queued' ? 'continuation_not_queued' : '' }
  const { close } = mount()
  expect(await screen.findByText('订单明细')).toBeVisible()
  const actions = within(screen.getByRole('region', { name: '阶段操作' }))
  if (state === 'not-queued') expect(await actions.findByRole('button', { name: '重试提取' })).toBeEnabled()
  if (state === 'succeeded') expect(await actions.findByRole('button', { name: '查看本次提取' })).toBeEnabled()
  for (const name of ['开始生成', '编辑为新候选', '采用']) expect(actions.queryByRole('button', { name })).not.toBeInTheDocument()
  close()
})

it.each(['replaced', 'lost-after', 'lost-before', 'adoption-changed'])('recovers the unqueued extraction from the configuration workspace after %s', async mode => {
  slot = { ...slot, candidateId: 'config-a', currentToken: 'token-a', interfaceConfig: listing([manual]),
    capabilities: { unifiedEnabled: false, matchEnabled: false } }
  const original = { candidateId: 'config-a', snapshotId: 'snapshot-a', contentToken: 'token-a', attemptId: null, errorCode: 'continuation_not_queued' }
  continuation = original
  extractReply = body => {
    if (mode === 'adoption-changed') {
      slot = { ...slot, candidateId: 'config-b', currentToken: 'token-b', interfaceConfig: listing([row]) }
      return ok({ reason: 'concurrent_change' }, 409)
    }
    if (mode === 'lost-before' && writes(extractRun).length === 1) throw new TypeError('request never arrived')
    continuation = { ...original, attemptId: 'extract-a2', errorCode: '' }
    if (mode === 'replaced') return ok({ reason: 'continuation_changed', attemptId: 'extract-a2' }, 409)
    if (mode === 'lost-after') throw new TypeError('response lost after dispatch')
    return ok({ requestId: body.requestId, attemptId: 'extract-a2', replayed: false })
  }
  const { close } = mount()
  fireEvent.click(await screen.findByRole('button', { name: '重试提取' }))
  if (mode === 'lost-before') {
    fireEvent.click(await screen.findByRole('button', { name: '重试上次请求' }))
    expect(writes(extractRun)[1].body).toEqual(writes(extractRun)[0].body)
  }
  if (mode === 'adoption-changed') {
    expect(await screen.findByText('配置已被更新。已刷新最新版本，请复核后重试。')).toBeVisible()
    expect(await screen.findByText('退货申请')).toBeVisible()
    expect(onOpenExtraction).not.toHaveBeenCalled()
    expect(screen.queryByRole('button', { name: '重试提取' })).not.toBeInTheDocument()
  } else {
    await waitFor(() => expect(onOpenExtraction).toHaveBeenCalledWith({ attemptId: 'extract-a2', confirmationId: null,
      configCandidateId: 'config-a', configSnapshotId: 'snapshot-a', currentToken: 'token-a' }))
  }
  expect(writes(extractRun)).toHaveLength(mode === 'lost-before' ? 2 : 1)
  expect(writes(extractRun)[0].body).toMatchObject({ requiredCurrentSource: { expectedCurrentToken: 'token-a' },
    continuationRetry: { expectedAttemptId: null } })
  if (mode !== 'lost-before') expect(calls.some(call => call.path === '/continuation?candidateId=config-a&contentToken=token-a')).toBe(true)
  expect(chooseConnection).toHaveBeenCalledTimes(1)
  close()
})

it('renders a synthetic 20-interface no-graph snapshot through the read-only fallback', async () => {
  slot = { ...slot, candidateId: noGraphSnapshot.candidateId, interfaceConfig: noGraphSnapshot.interfaceConfig as InterfaceConfig }
  const { close } = mount()
  expect(await screen.findByText('该版本没有依赖图')).toBeVisible()
  expect(screen.getByText('示例接口 01')).toBeVisible()
  expect(screen.getByText('示例接口 20')).toBeVisible()
  expect(screen.getByText('GET /api/demo/items/01')).toBeVisible()
  expect(screen.getByText('20 个接口')).toBeVisible()
  expect(screen.getAllByText('demo-service')).toHaveLength(20)
  expect(screen.getByText('只读')).toBeVisible()
  expect(screen.queryByRole('button', { name: /从配置移除接口/ })).not.toBeInTheDocument()
  close()
})

it('shows a read-only complete selection for a version without a dependency graph', async () => {
  slot = { ...slot, candidateId: 'adopted-v1', interfaceConfig: listing([row]) }
  const { close } = mount()
  expect(await screen.findByText('退货申请')).toBeVisible()
  expect(screen.getByText('该版本没有依赖图')).toBeVisible()
  expect(screen.getByText('只读')).toBeVisible()
  expect(screen.getByText('GET /returns')).toBeVisible()
  expect(screen.queryByRole('button', { name: /从配置移除接口/ })).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: '添加接口' })).not.toBeInTheDocument()
  close()
})

it('removes an unassigned interface from the configuration and restores it through the undo receipt', async () => {
  slot.capabilities!.dependencyGraphEnabled = true
  candidate = makeCandidate([row, manual])
  candidate.interfaceConfig.graph = { schemaVersion: 'api_dependency_graph/1.0', scenarios: [{
    scenarioId: 'scene', title: '场景', targetStepId: null, inputs: [], dependencies: [],
    steps: [{ stepId: 'step-a', interfaceId: 'a', source: 'manual', evidenceRefs: [] }],
  }] }
  const { close } = mount()
  fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))
  const pool = await screen.findByRole('region', { name: '接口资源池' })
  expect(within(pool).getByText('订单明细')).toBeVisible()
  expect(within(pool).getByTitle('GET /returns')).toBeVisible()
  expect(within(pool).getByText('未关联仓库')).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: '从配置移除接口 订单明细' }))
  const dialog = (await screen.findByText('从配置移除接口？')).closest('.ant-modal') as HTMLElement
  await waitFor(() => expect(within(dialog).getByText('这是配置级移除，不是「移除步骤」')).toBeVisible())
  expect(within(dialog).getByText('该接口没有编入任何场景，移除只改变配置选集，不会影响依赖图。')).toBeVisible()
  fireEvent.click(within(dialog).getByRole('button', { name: '从配置移除' }))
  expect(await screen.findByText('已从配置移除「订单明细」')).toBeVisible()
  expect(writes('/candidates/version-2')[0].body).toMatchObject({ removeInterfaceIds: ['b'] })
  expect(screen.queryByText('订单明细')).not.toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: '撤销补回' }))
  await waitFor(() => expect(writes('/candidates/version-2')).toHaveLength(2))
  expect(writes('/candidates/version-2')[1].body).toMatchObject({ addInterfaceIds: ['b'] })
  await waitFor(() => expect(screen.queryByText('已从配置移除「订单明细」')).not.toBeInTheDocument())
  expect(await screen.findByText('已把「订单明细」补回选集；原移除清理的场景步骤和连线没有恢复，需要重新添加。')).toBeVisible()
  expect(screen.getByText('已补回')).toBeVisible()
  expect(screen.getByText('订单明细')).toBeVisible()
  click('查看当前内容')
  expect(await screen.findByText('尚未采用')).toBeVisible()
  expect(screen.queryByText(/已把「订单明细」补回选集/)).not.toBeInTheDocument()
  expect(screen.queryByText('已补回')).not.toBeInTheDocument()
  fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))
  expect(await screen.findByText(/已把「订单明细」补回选集/)).toBeVisible()
  const undoAlert = screen.getByText(/已把「订单明细」补回选集/).closest('.ant-alert') as HTMLElement
  fireEvent.click(undoAlert.querySelector('.ant-alert-close-icon') as HTMLElement)
  expect(screen.queryByText(/已把「订单明细」补回选集/)).not.toBeInTheDocument()
  close()
})

it('removes an interface from the selected step inspector with its scene impact', async () => {
  slot.capabilities!.dependencyGraphEnabled = true
  candidate = makeCandidate([row])
  candidate.interfaceConfig.graph = { schemaVersion: 'api_dependency_graph/1.0', scenarios: [{
    scenarioId: 'scene', title: '场景', targetStepId: null, inputs: [], dependencies: [],
    steps: [{ stepId: 'step-a', interfaceId: 'a', source: 'manual', evidenceRefs: [] }],
  }] }
  const { close } = mount()
  fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))
  fireEvent.click(await screen.findByRole('button', { name: '退货申请' }))
  fireEvent.click(await screen.findByRole('button', { name: '从配置移除接口 退货申请' }))
  const dialog = (await screen.findByText('从配置移除接口？')).closest('.ant-modal') as HTMLElement
  await waitFor(() => expect(within(dialog).getByText('影响 1 个场景 · 1 个步骤 · 0 条连线')).toBeVisible())
  expect(within(dialog).getByText('这是配置级移除，不是「移除步骤」')).toBeVisible()
  expect(screen.getByRole('button', { name: '移除步骤' })).toBeVisible()
  fireEvent.click(within(dialog).getByRole('button', { name: '从配置移除' }))
  expect(await screen.findByText('已从配置移除「退货申请」')).toBeVisible()
  expect(writes('/candidates/version-2')[0].body).toMatchObject({ removeInterfaceIds: ['a'] })
  close()
})

it('keeps the full pool accessible when every interface is referenced by a step', async () => {
  slot.capabilities!.dependencyGraphEnabled = true
  candidate = makeCandidate([row])
  candidate.interfaceConfig.graph = { schemaVersion: 'api_dependency_graph/1.0', scenarios: [{
    scenarioId: 'scene', title: '场景', targetStepId: null, inputs: [], dependencies: [],
    steps: [{ stepId: 'step-a', interfaceId: 'a', source: 'manual', evidenceRefs: [] }],
  }] }
  const { close } = mount()
  fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))
  expect(await screen.findByRole('button', { name: '退货申请' })).toBeVisible()
  const pool = screen.getByRole('region', { name: '接口资源池' })
  expect(within(pool).getByRole('button', { name: '当前未编入 0' })).toHaveAttribute('aria-pressed', 'true')
  expect(within(pool).queryByText('退货申请')).not.toBeInTheDocument()
  fireEvent.click(within(pool).getByRole('button', { name: '全部选集 1' }))
  expect(within(pool).getByText('退货申请')).toBeVisible()
  close()
})

it('prevents duplicate quick joins while allowing deliberate reuse from the interface library', async () => {
  slot.capabilities!.dependencyGraphEnabled = true
  candidate = makeCandidate([row, manual])
  candidate.interfaceConfig.graph = { schemaVersion: 'api_dependency_graph/1.0', scenarios: [{
    scenarioId: 'scene', title: '跨阶段复用接口', targetStepId: null, inputs: [], dependencies: [],
    steps: [{ stepId: 'existing', interfaceId: 'b', source: 'manual', evidenceRefs: [] }],
  }] }
  const { close } = mount()
  fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))
  const pool = await screen.findByRole('region', { name: '接口资源池' })
  fireEvent.click(within(pool).getByRole('button', { name: '全部选集 2' }))
  expect(within(pool).getByRole('button', { name: '加入当前场景 订单明细' })).toBeDisabled()
  click('添加接口')
  click('选择订单明细')
  click('添加到画布')
  click('保存草稿')
  await waitFor(() => expect(writes('/candidates/version-2')).toHaveLength(1))
  const body = writes('/candidates/version-2')[0].body
  const steps = (body.graph as DependencyGraph).scenarios[0].steps
  expect(steps.map(step => step.interfaceId)).toEqual(['b', 'b'])
  expect(steps[1].stepId).not.toBe(steps[0].stepId)
  expect(body.addInterfaceIds).toEqual([])
  close()
})

it('hides config removal for a read-only role with a graph version', async () => {
  allowWrite = false
  slot.capabilities!.dependencyGraphEnabled = true
  candidate = makeCandidate([row])
  candidate.interfaceConfig.graph = { schemaVersion: 'api_dependency_graph/1.0', scenarios: [{
    scenarioId: 'scene', title: '场景', targetStepId: null, inputs: [], dependencies: [],
    steps: [{ stepId: 'step-a', interfaceId: 'a', source: 'manual', evidenceRefs: [] }],
  }] }
  const { close } = mount()
  fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))
  fireEvent.click(await screen.findByRole('button', { name: '退货申请' }))
  expect(screen.queryByRole('button', { name: /从配置移除接口/ })).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: '移除步骤' })).not.toBeInTheDocument()
  close()
})

it('reports a missing interface instead of silently closing the removal flow', async () => {
  slot.capabilities!.dependencyGraphEnabled = true
  candidate = makeCandidate([row])
  candidate.interfaceConfig.graph = { schemaVersion: 'api_dependency_graph/1.0', scenarios: [{
    scenarioId: 'scene', title: '场景', targetStepId: null, inputs: [], dependencies: [],
    steps: [{ stepId: 'ghost-step', interfaceId: 'missing', source: 'manual', evidenceRefs: [] }],
  }] }
  const { close } = mount()
  fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))
  fireEvent.click(await screen.findByRole('button', { name: 'missing' }))
  fireEvent.click(await screen.findByRole('button', { name: '从配置移除接口 missing' }))
  expect(await screen.findByText('未找到该接口的最新定义，请刷新后重试。')).toBeVisible()
  expect(screen.queryByText('从配置移除接口？')).not.toBeInTheDocument()
  close()
})

it('derives a new candidate when removing from the current version and retries a failed derive', async () => {
  slot = { ...slot, candidateId: 'adopted-v1', interfaceConfig: { ...listing([row]),
    graph: { schemaVersion: 'api_dependency_graph/1.0', scenarios: [{
      scenarioId: 'adopted-scene', title: '已采用场景', targetStepId: null, inputs: [], dependencies: [],
      steps: [{ stepId: 'step-a', interfaceId: 'a', source: 'manual', evidenceRefs: [] }],
    }] } } }
  adoptedDetailReply = async () => ok({ ...makeCandidate(), candidateId: 'adopted-v1', editable: false, interfaceConfig: slot.interfaceConfig })
  slot.capabilities!.dependencyGraphEnabled = true
  failDerive = true
  const { close } = mount()
  fireEvent.click(await screen.findByRole('button', { name: '退货申请' }))
  fireEvent.click(await screen.findByRole('button', { name: '从配置移除接口 退货申请' }))
  const dialog = (await screen.findByText('从配置移除接口？')).closest('.ant-modal') as HTMLElement
  expect(within(dialog).getByText(/所有场景中引用它的步骤、连线、场景输入、目标步骤和人工复核记录会被清理/)).toBeInTheDocument()
  expect(within(dialog).queryByText(/target_step_id|business_reviews/)).not.toBeInTheDocument()
  fireEvent.click(await within(dialog).findByRole('button', { name: '从配置移除' }))
  await waitFor(() => expect(within(dialog).getByText('配置已被更新。已刷新最新版本，请复核后重试。')).toBeVisible())
  expect(screen.getByText('从配置移除接口？')).toBeVisible()
  fireEvent.click(within(dialog).getByRole('button', { name: '重新确认移除' }))
  await waitFor(() => expect(writes('/candidates/adopted-v1/derive')).toHaveLength(2))
  expect(writes('/candidates/adopted-v1/derive').map(write => write.body)).toEqual([
    expect.objectContaining({ removeInterfaceIds: ['a'] }),
    expect.objectContaining({ removeInterfaceIds: ['a'] }),
  ])
  await waitFor(() => expect(screen.queryByText('从配置移除接口？')).not.toBeInTheDocument())
  close()
})

it('does not retry a removal on a different candidate after switching versions', async () => {
  slot.capabilities!.dependencyGraphEnabled = true
  candidate = makeCandidate([row])
  candidate.interfaceConfig.graph = { schemaVersion: 'api_dependency_graph/1.0', scenarios: [{
    scenarioId: 'scene', title: '场景', targetStepId: null, inputs: [], dependencies: [],
    steps: [{ stepId: 'step-a', interfaceId: 'a', source: 'manual', evidenceRefs: [] }],
  }] }
  extraCandidate = { ...makeCandidate([row]), candidateId: 'candidate-b', candidateToken: 'other-token' }
  failEdit = true
  const { close } = mount()
  fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))
  fireEvent.click(await screen.findByRole('button', { name: '退货申请' }))
  fireEvent.click(await screen.findByRole('button', { name: '从配置移除接口 退货申请' }))
  const dialog = (await screen.findByText('从配置移除接口？')).closest('.ant-modal') as HTMLElement
  expect(within(dialog).getByText(/所有场景中引用它的步骤、连线、场景输入、目标步骤和人工复核记录会被清理/)).toBeInTheDocument()
  expect(within(dialog).queryByText(/target_step_id|business_reviews/)).not.toBeInTheDocument()
  fireEvent.click(await within(dialog).findByRole('button', { name: '从配置移除' }))
  await waitFor(() => expect(within(dialog).getByText('配置已被更新。已刷新最新版本，请复核后重试。')).toBeVisible())
  fireEvent.click(within(dialog).getByRole('button', { name: /取\s*消/ }))
  expect(await screen.findByRole('button', { name: '重试移除' })).toBeVisible()
  fireEvent.click(await screen.findByRole('button', { name: /候选 candidat/ }))
  await waitFor(() => expect(screen.queryByRole('button', { name: /候选 candidat/ })).not.toBeInTheDocument())
  expect(screen.getByRole('button', { name: /候选 version-/ })).toBeVisible()
  expect(screen.queryByRole('button', { name: '重试移除' })).not.toBeInTheDocument()
  close()
})

function configWithReference(title: string, stepId = 'step-a') {
  const config = makeCandidate()
  config.interfaceConfig.graph!.scenarios = [{
    scenarioId: 'scene', title, targetStepId: null, inputs: [], dependencies: [],
    steps: [{ stepId, interfaceId: 'a', source: 'manual', evidenceRefs: [] }],
  }]
  return config
}

it('requires a fresh impact review when the current adoption changes with the removal dialog open', async () => {
  slot.capabilities!.dependencyGraphEnabled = true
  const old = { ...configWithReference('版本 A 的场景'), candidateId: 'adopted-v1', editable: false }
  const next = { ...configWithReference('版本 B 新关联的场景', 'new-step'), candidateId: 'candidate-b', candidateToken: 'b-token', editable: false }
  slot = { ...slot, candidateId: old.candidateId, interfaceConfig: old.interfaceConfig }
  adoptedCandidates.set(old.candidateId, old)
  extraCandidate = next
  const { client, close } = mount()
  fireEvent.click(await screen.findByRole('button', { name: '退货申请' }))
  fireEvent.click(await screen.findByRole('button', { name: '从配置移除接口 退货申请' }))
  const dialog = (await screen.findByText('从配置移除接口？')).closest('.ant-modal') as HTMLElement
  await waitFor(() => expect(within(dialog).getByText('版本 A 的场景')).toBeVisible())
  const originalConfirm = within(dialog).getByRole('button', { name: '从配置移除' })
  slot = { ...slot, candidateId: next.candidateId, currentToken: 'adoption-b', interfaceConfig: next.interfaceConfig }
  act(() => {
    client.setQueryData(configCurrentKey('req'), slot)
    fireEvent.click(originalConfirm)
  })
  await waitFor(() => expect(within(dialog).getByText('版本 B 新关联的场景')).toBeVisible())
  expect(writes('/candidates/candidate-b/derive')).toHaveLength(0)
  fireEvent.click(await within(dialog).findByRole('button', { name: '重新确认移除' }))
  await waitFor(() => expect(writes('/candidates/candidate-b/derive')[0]?.body).toMatchObject({
    expectedCandidateToken: 'b-token', removeInterfaceIds: ['a'],
  }))
  close()
})

it('reviews removal from the same detail version as the token even when the current read is behind', async () => {
  slot.capabilities!.dependencyGraphEnabled = true
  const old = { ...configWithReference('当前读取的旧场景'), candidateId: 'adopted-v1', editable: false }
  const latest = { ...old, candidateToken: 'new-token', interfaceConfig: configWithReference('候选详情的新引用', 'new-step').interfaceConfig }
  slot = { ...slot, candidateId: old.candidateId, interfaceConfig: old.interfaceConfig }
  adoptedCandidates.set(old.candidateId, old)
  const { client, close } = mount()
  fireEvent.click(await screen.findByRole('button', { name: '退货申请' }))
  fireEvent.click(await screen.findByRole('button', { name: '从配置移除接口 退货申请' }))
  const dialog = (await screen.findByText('从配置移除接口？')).closest('.ant-modal') as HTMLElement
  await waitFor(() => expect(within(dialog).getByText('当前读取的旧场景')).toBeVisible())
  const originalConfirm = within(dialog).getByRole('button', { name: '从配置移除' })
  act(() => {
    client.setQueryData(configDetailKey('req', old.candidateId), latest)
    fireEvent.click(originalConfirm)
  })
  await waitFor(() => expect(within(dialog).getByText('候选详情的新引用')).toBeVisible())
  expect(writes('/candidates/adopted-v1/derive')).toHaveLength(0)
  fireEvent.click(within(dialog).getByRole('button', { name: '重新确认移除' }))
  await waitFor(() => expect(writes('/candidates/adopted-v1/derive')[0]?.body).toMatchObject({
    expectedCandidateToken: 'new-token', removeInterfaceIds: ['a'],
  }))
  close()
})

it('keeps the original removal impact visible while a timed-out request is replayed', async () => {
  slot.capabilities!.dependencyGraphEnabled = true
  const original = { ...configWithReference('待回执候选 A 的场景'), candidateId: 'adopted-v1', editable: false }
  const latest = { ...configWithReference('新采用候选 B 的场景'), candidateId: 'candidate-b', candidateToken: 'b-token', editable: false }
  slot = { ...slot, candidateId: original.candidateId, interfaceConfig: original.interfaceConfig }
  adoptedCandidates.set(original.candidateId, original)
  extraCandidate = latest
  adoptedDeriveReply = async () => {
    slot = { ...slot, candidateId: latest.candidateId, currentToken: 'adoption-b', interfaceConfig: latest.interfaceConfig }
    return ok({ reason: 'timeout' }, 408)
  }
  const { close } = mount()
  fireEvent.click(await screen.findByRole('button', { name: '退货申请' }))
  fireEvent.click(await screen.findByRole('button', { name: '从配置移除接口 退货申请' }))
  const dialog = (await screen.findByText('从配置移除接口？')).closest('.ant-modal') as HTMLElement
  await waitFor(() => expect(within(dialog).getByText('待回执候选 A 的场景')).toBeVisible())
  fireEvent.click(within(dialog).getByRole('button', { name: '从配置移除' }))
  const retry = await within(dialog).findByRole('button', { name: '重试上次请求' })
  expect(within(dialog).getByText('待回执候选 A 的场景')).toBeVisible()
  expect(within(dialog).getByText(/原请求候选.*adopted-v1/)).toBeVisible()
  expect(within(dialog).queryByText('新采用候选 B 的场景')).not.toBeInTheDocument()
  expect(within(dialog).getByRole('button', { name: '从配置移除' })).toBeDisabled()
  let finishReplay!: (response: Response) => void
  adoptedDeriveReply = () => new Promise(resolve => { finishReplay = resolve })
  fireEvent.click(retry)
  const originalWrites = writes('/candidates/adopted-v1/derive')
  expect(originalWrites).toHaveLength(2)
  expect(originalWrites[1].body).toEqual(originalWrites[0].body)
  expect(within(dialog).getByText('待回执候选 A 的场景')).toBeVisible()
  await act(async () => finishReplay(ok({ reason: 'concurrent_change' }, 409)))
  await waitFor(() => expect(within(dialog).getByText('新采用候选 B 的场景')).toBeVisible())
  expect(writes('/candidates/candidate-b/derive')).toHaveLength(0)
  fireEvent.click(await within(dialog).findByRole('button', { name: '重新确认移除' }))
  await waitFor(() => expect(writes('/candidates/candidate-b/derive')[0]?.body).toMatchObject({ expectedCandidateToken: 'b-token' }))
  close()
})

it('blocks cached removal tokens when the candidate detail is invalidated or a 409 refresh fails', async () => {
  slot.capabilities!.dependencyGraphEnabled = true
  const original = { ...configWithReference('旧候选详情'), candidateId: 'adopted-v1', editable: false }
  const latest = { ...original, candidateToken: 'renewed-token', interfaceConfig: configWithReference('回读恢复后的影响').interfaceConfig }
  slot = { ...slot, candidateId: original.candidateId, interfaceConfig: original.interfaceConfig }
  const derivePath = '/candidates/adopted-v1/derive'
  failDerive = true
  adoptedDetailReply = async () => writes(derivePath).length ? ok({}, 503) : ok(original)
  const { client, close } = mount()
  fireEvent.click(await screen.findByRole('button', { name: '退货申请' }))
  fireEvent.click(await screen.findByRole('button', { name: '从配置移除接口 退货申请' }))
  const dialog = (await screen.findByText('从配置移除接口？')).closest('.ant-modal') as HTMLElement
  const confirm = within(dialog).getByRole('button', { name: '从配置移除' })
  const queryKey = configDetailKey('req', original.candidateId)
  act(() => {
    void client.invalidateQueries({ queryKey, exact: true, refetchType: 'none' })
    fireEvent.click(confirm)
  })
  expect(writes(derivePath)).toHaveLength(0)
  await waitFor(() => expect(confirm).toBeDisabled())
  await act(async () => client.refetchQueries({ queryKey, exact: true }))
  fireEvent.click(confirm)
  await screen.findByText('读取依赖图编辑版本失败')
  const retry = within(dialog).getByRole('button', { name: '重新确认移除' })
  await waitFor(() => expect(retry).toBeDisabled())
  fireEvent.click(retry)
  expect(writes(derivePath)).toHaveLength(1)
  adoptedDetailReply = async () => ok(latest)
  await act(async () => client.refetchQueries({ queryKey, exact: true }))
  await waitFor(() => expect(within(dialog).getByText('回读恢复后的影响')).toBeVisible())
  fireEvent.click(retry)
  await waitFor(() => expect(writes(derivePath)[1]?.body).toMatchObject({ expectedCandidateToken: 'renewed-token' }))
  close()
})

it('refreshes removal impact after a 409 and requires confirmation again from the stage retry', async () => {
  slot.capabilities!.dependencyGraphEnabled = true
  candidate = configWithReference('原有引用')
  failedEditReplacement = { ...configWithReference('409 后的新引用', 'new-step'), candidateToken: 'new-token' }
  failEdit = true
  const { close } = mount()
  fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))
  fireEvent.click(await screen.findByRole('button', { name: '退货申请' }))
  fireEvent.click(await screen.findByRole('button', { name: '从配置移除接口 退货申请' }))
  const dialog = (await screen.findByText('从配置移除接口？')).closest('.ant-modal') as HTMLElement
  fireEvent.click(within(dialog).getByRole('button', { name: '从配置移除' }))
  await waitFor(() => expect(within(dialog).getByText('409 后的新引用')).toBeVisible())
  fireEvent.click(within(dialog).getByRole('button', { name: /取\s*消/ }))
  click('添加场景')
  fireEvent.change(screen.getByLabelText('场景名称'), { target: { value: '本地图草稿' } })
  fireEvent.click(within(await screen.findByRole('dialog', { name: '添加场景' })).getByRole('button', { name: '添加场景' }))
  const retry = within(screen.getByRole('region', { name: '阶段操作' })).getByRole('button', { name: '重试移除' })
  expect(retry).toBeDisabled()
  fireEvent.click(retry)
  expect(writes('/candidates/version-2')).toHaveLength(1)
  click('放弃草稿')
  fireEvent.click(retry)
  const renewed = (await screen.findByText('从配置移除接口？')).closest('.ant-modal') as HTMLElement
  await waitFor(() => expect(within(renewed).getByText('409 后的新引用')).toBeVisible())
  expect(writes('/candidates/version-2')).toHaveLength(1)
  fireEvent.click(within(renewed).getByRole('button', { name: '重新确认移除' }))
  await waitFor(() => expect(writes('/candidates/version-2')[1]?.body).toMatchObject({
    expectedCandidateToken: 'new-token', removeInterfaceIds: ['a'],
  }))
  close()
})

it.each([false, true])('locks candidate and graph edits during immediate supplement preparation (adoption changes: %s)', async changed => {
  slot.capabilities!.dependencyGraphEnabled = true
  const current = configWithReference('当前场景')
  current.interfaceConfig.matchReport = matchReport()
  slot = { ...slot, candidateId: 'adopted-v1', interfaceConfig: current.interfaceConfig }
  extraCandidate = { ...configWithReference('其他候选'), candidateId: 'candidate-b' }
  let release!: (response: Response) => void
  adoptedDetailReply = () => new Promise(resolve => { release = resolve })
  const { client, close } = mount()
  const tile = await screen.findByRole('button', { name: /候选 candidat/ })
  fireEvent.click(await screen.findByRole('button', { name: /查看匹配明细/ }))
  fireEvent.click(screen.getByRole('button', { name: /^未覆盖原因/ }))
  fireEvent.click(screen.getByRole('button', { name: '补选接口 订单明细' }))
  const match = await screen.findByRole('dialog', { name: '匹配明细' })
  fireEvent.click(match.querySelector('.ant-drawer-close')!)
  expect(tile).toBeDisabled()
  fireEvent.click(tile)
  expect(screen.queryByRole('button', { name: '添加场景' })).not.toBeInTheDocument()
  if (changed) {
    slot = { ...slot, candidateId: 'candidate-b', currentToken: 'new-current', interfaceConfig: extraCandidate.interfaceConfig }
    act(() => { client.setQueryData(configCurrentKey('req'), slot) })
  }
  adoptedDetailReply = undefined
  await act(async () => release(ok({ ...current, candidateId: 'adopted-v1', editable: false })))
  if (changed) {
    expect(await screen.findByText(/配置版本已变化/)).toBeVisible()
    expect(writes('/candidates/adopted-v1/derive')).toHaveLength(0)
  } else {
    await waitFor(() => expect(writes('/candidates/adopted-v1/derive')).toHaveLength(1))
  }
  close()
})

it('does not promise generation when the account cannot execute', async () => {
  allowExecute = false
  slot.capabilities = { unifiedEnabled: true, matchEnabled: true }
  const { close } = mount()
  expect(await screen.findByText('当前没有可用的接口配置。当前账号没有生成权限或权限尚未加载，无法在此新建配置。')).toBeVisible()
  expect(screen.queryByRole('button', { name: '开始生成' })).not.toBeInTheDocument()
  close()
})

it('shows the empty state without mutation entries when matching is unavailable and no configuration exists', async () => {
  slot.capabilities = { unifiedEnabled: true, matchEnabled: false }
  const { close } = mount()
  expect(await screen.findByText('当前没有可用的接口配置。自动匹配未启用，无法在此新建配置；请联系管理员开启自动匹配。')).toBeVisible()
  for (const name of ['开始生成', '从接口库添加', '加入清单', '添加场景', '添加接口', '采用']) {
    expect(screen.queryByRole('button', { name })).not.toBeInTheDocument()
  }
  expect(screen.queryByRole('button', { name: /从配置移除接口/ })).not.toBeInTheDocument()
  expect(writes('/candidates')).toHaveLength(0)
  close()
})


function matchReport(): InterfaceConfigMatchReport {
  return { actions: [
    { actionId: 'create', order: 1, scenarioId: 'order', scenarioTitle: '订单', verb: '创建', object: '订单', required: true,
      material: [{ sourceBlockId: 'B1', locator: '第1段', quote: '通过 POST /orders 创建订单' }],
      coverage: [{ interfaceId: 'a', fit: 'direct', versionChanged: false, unverifiedFields: 2,
        fields: [{ dimension: 'business_identity', fieldPath: '/path', note: '业务一致', judgment: 'supports' },
          { dimension: 'request_field', fieldPath: '/requestSummary/fields/0', note: '字段一致', judgment: 'matches' }],
        quotes: [{ locator: '第1段', quote: 'POST /orders' }] }],
      candidates: [] },
    { actionId: 'export', order: 2, scenarioId: 'order', scenarioTitle: '订单', verb: '导出', object: '订单', required: false,
      material: [{ sourceBlockId: 'B2', locator: '第3段', quote: '把任务导出为 CSV' }], coverage: [],
      candidates: [{ interfaceId: 'b', name: '订单明细', method: 'GET', path: '/orders/export', softwareRepositoryName: '订单服务', fit: 'semantic' }],
      reasonCode: 'not_selected', reasonDetail: '检索到可补选的命中接口，但都不在当前配置选集里。' },
  ] }
}

function coveringReport(interfaceId: string, name: string): InterfaceConfigMatchReport {
  return { actions: [
    { actionId: 'order-detail-action', order: 1, scenarioId: 'order', scenarioTitle: '订单', verb: '查询', object: name, required: false,
      material: [], candidates: [],
      coverage: [{ interfaceId, fit: 'semantic', versionChanged: false, fields: [], quotes: [] }] },
  ] }
}

it('leads with the match conclusion and adds an uncovered interface without adding a step', async () => {
  slot.capabilities!.dependencyGraphEnabled = true
  candidate = makeCandidate()
  candidate.interfaceConfig.matchReport = matchReport()
  candidate.interfaceConfig.graph = { schemaVersion: 'api_dependency_graph/1.0', scenarios: [{
    scenarioId: 'order', title: '订单', targetStepId: 'detail', inputs: [], dependencies: [],
    steps: [{ stepId: 'detail', interfaceId: 'a', source: 'manual', evidenceRefs: [] }],
  }] }
  const { close } = mount()
  fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))
  expect(await screen.findByLabelText('匹配结论')).toHaveTextContent(/匹配到 1 个接口.*配置选集 1 个.*覆盖 1 \/ 2 个动作/)
  fireEvent.click(screen.getByRole('button', { name: /查看匹配明细/ }))
  expect(screen.getByRole('button', { name: /已覆盖动作/ })).toHaveAttribute('aria-pressed', 'true')
  expect(screen.getByText('第1段')).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: '定位创建订单' }))
  expect(await screen.findByRole('button', { name: '移除步骤' })).toBeVisible()
  await waitFor(() => expect(screen.queryByRole('dialog', { name: '匹配明细' })).not.toBeInTheDocument())
  fireEvent.click(screen.getByRole('button', { name: /查看匹配明细/ }))
  fireEvent.click(await screen.findByRole('button', { name: /未覆盖原因/ }))
  expect(screen.getByText('接口未入选集')).toBeVisible()
  expect(screen.getByText('检索到可补选的命中接口，但都不在当前配置选集里。')).toBeVisible()
  expect(screen.getByText('把任务导出为 CSV')).toBeVisible()
  expect(screen.getByRole('button', { name: '复制位置' })).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: /接口依据/ }))
  expect(screen.getByText('业务一致')).toBeInTheDocument()
  expect(screen.getByText('支持')).toBeInTheDocument()
  expect(screen.getByText('字段匹配')).toBeInTheDocument()
  expect(screen.getByText('另有 2 项字段差异无法判断，未计为证据')).toBeInTheDocument()
  expect(screen.getByText('POST /orders')).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: /未覆盖原因/ }))
  fireEvent.click(screen.getByRole('button', { name: '补选接口 订单明细' }))
  expect(await screen.findByText(/已把「订单明细」补入配置选集，覆盖动作「导出订单」/)).toBeVisible()
  expect(await screen.findByText(/已补入正在查看的候选 version-/)).toBeVisible()
  expect(screen.queryByText(/已更新当前候选/)).not.toBeInTheDocument()
  await waitFor(() => expect(writes('/candidates/version-2')).toHaveLength(1))
  expect(writes('/candidates/version-2')[0].body).toMatchObject({ addInterfaceIds: ['b'] })
  expect(screen.queryByRole('button', { name: '订单明细' })).not.toBeInTheDocument()
  close()
})

it('highlights a located interface without claiming it was restored', async () => {
  slot.capabilities!.dependencyGraphEnabled = true
  candidate = makeCandidate([row, manual])
  candidate.interfaceConfig.matchReport = coveringReport('b', '订单明细')
  candidate.interfaceConfig.graph = { schemaVersion: 'api_dependency_graph/1.0', scenarios: [{
    scenarioId: 'order', title: '订单', targetStepId: 'detail', inputs: [], dependencies: [],
    steps: [{ stepId: 'detail', interfaceId: 'a', source: 'manual', evidenceRefs: [] }],
  }] }
  const { close } = mount()
  fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))
  fireEvent.click(await screen.findByRole('button', { name: /查看匹配明细/ }))
  fireEvent.click(screen.getByRole('button', { name: '定位接口 订单明细' }))
  const pool = await screen.findByRole('region', { name: '接口资源池' })
  await waitFor(() => expect(within(pool).getByRole('button', { name: /^全部选集/ })).toHaveAttribute('aria-pressed', 'true'))
  expect(within(pool).getByText('订单明细')).toBeVisible()
  // Locating is not the undo of a removal, so it must not borrow the restored label.
  expect(screen.queryByText('已补回')).not.toBeInTheDocument()
  close()
})

it('locates through the rendered graph after a draft adds the step', async () => {
  slot.capabilities!.dependencyGraphEnabled = true
  candidate = makeCandidate([row, manual])
  candidate.interfaceConfig.matchReport = coveringReport('b', '订单明细')
  candidate.interfaceConfig.graph = { schemaVersion: 'api_dependency_graph/1.0', scenarios: [{
    scenarioId: 'order', title: '订单', targetStepId: 'detail', inputs: [], dependencies: [],
    steps: [{ stepId: 'detail', interfaceId: 'a', source: 'manual', evidenceRefs: [] }],
  }] }
  const { close } = mount()
  fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))
  fireEvent.click(await screen.findByRole('button', { name: '添加接口' }))
  click('选择订单明细')
  fireEvent.click(screen.getByRole('button', { name: '添加到画布' }))
  // The saved graph still has no step for it, so selecting the other step proves where locate lands.
  fireEvent.click(screen.getByRole('button', { name: '退货申请' }))
  const inspector = document.querySelector('[aria-label="关系配置"]') as HTMLElement
  expect(within(inspector).getByText('退货申请')).toBeVisible()
  fireEvent.click(await screen.findByRole('button', { name: /查看匹配明细/ }))
  fireEvent.click(screen.getByRole('button', { name: '定位接口 订单明细' }))
  await waitFor(() => expect(within(screen.getByRole('complementary', { name: '关系配置' })).getByText('订单明细')).toBeVisible())
  expect(screen.queryByText('已补回')).not.toBeInTheDocument()
  close()
})

it('locates through the rendered graph after a draft removes the step', async () => {
  slot.capabilities!.dependencyGraphEnabled = true
  candidate = makeCandidate([row, manual])
  candidate.interfaceConfig.matchReport = coveringReport('b', '订单明细')
  candidate.interfaceConfig.graph = { schemaVersion: 'api_dependency_graph/1.0', scenarios: [{
    scenarioId: 'order', title: '订单', targetStepId: 'step-b', inputs: [], dependencies: [],
    steps: [{ stepId: 'detail', interfaceId: 'a', source: 'manual', evidenceRefs: [] },
      { stepId: 'step-b', interfaceId: 'b', source: 'manual', evidenceRefs: [] }],
  }] }
  const { close } = mount()
  fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))
  fireEvent.click(await screen.findByRole('button', { name: '订单明细' }))
  click('移除步骤')
  fireEvent.click(await screen.findByRole('button', { name: /查看匹配明细/ }))
  fireEvent.click(screen.getByRole('button', { name: '定位接口 订单明细' }))
  // The saved graph still has the step, so only the draft graph can say it is unassigned now.
  const pool = await screen.findByRole('region', { name: '接口资源池' })
  await waitFor(() => expect(within(pool).getByRole('button', { name: /^全部选集/ })).toHaveAttribute('aria-pressed', 'true'))
  expect(within(pool).getByText('订单明细')).toBeVisible()
  close()
})

it('reports matched interfaces instead of the selected interface count', async () => {
  slot.capabilities!.dependencyGraphEnabled = true
  // Two selected interfaces, but only one of them carries match evidence.
  candidate = makeCandidate([row, manual])
  candidate.interfaceConfig.matchReport = { actions: [
    { actionId: 'create', order: 1, scenarioId: 'order', scenarioTitle: '订单', verb: '创建', object: '订单', required: true,
      material: [], candidates: [], coverage: [{ interfaceId: 'a', fit: 'direct', versionChanged: false, fields: [], quotes: [] }] },
    { actionId: 'export', order: 2, scenarioId: 'order', scenarioTitle: '订单', verb: '导出', object: '订单', required: false,
      material: [], candidates: [], coverage: [], reasonCode: 'not_selected',
      reasonDetail: '检索到可补选的命中接口，但都不在当前配置选集里。' },
  ] }
  const { close } = mount()
  fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))
  const summary = await screen.findByLabelText('匹配结论')
  expect(summary).toHaveTextContent('匹配到 1 个接口')
  expect(summary).not.toHaveTextContent('匹配到 2 个接口')
  fireEvent.click(within(summary).getByRole('button', { name: /查看匹配明细/ }))
  expect(within(screen.getByRole('dialog', { name: '匹配明细' })).getByRole('button', { name: /^已覆盖动作/ })).toHaveTextContent(/1\s*个动作/)
  expect(within(screen.getByRole('dialog', { name: '匹配明细' })).getByRole('button', { name: /^未覆盖原因/ })).toHaveTextContent(/1\s*个动作/)
  expect(within(screen.getByRole('dialog', { name: '匹配明细' })).getByRole('button', { name: /^接口依据/ })).toHaveTextContent(/1\s*个接口/)
  close()
})

it('explains an uncovered action with the backend reason and points at the read-only evidence', async () => {
  slot.capabilities!.dependencyGraphEnabled = true
  candidate = makeCandidate([row])
  candidate.interfaceConfig.matchReport = { actions: [
    { actionId: 'create', order: 1, scenarioId: 'order', scenarioTitle: '订单', verb: '创建', object: '订单', required: true,
      material: [], candidates: [], coverage: [{ interfaceId: 'a', fit: 'direct', versionChanged: false, fields: [], quotes: [] }] },
    { actionId: 'revert', order: 2, scenarioId: 'order', scenarioTitle: '订单', verb: '撤回', object: '订单', required: false,
      material: [], coverage: [], reasonCode: 'search_incomplete',
      reasonDetail: '目录中没有撤回订单的接口，比较范围不完整。',
      candidates: [] },
  ] }
  const { close } = mount()
  fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))
  fireEvent.click(await screen.findByRole('button', { name: /查看匹配明细/ }))
  fireEvent.click(screen.getByRole('button', { name: /^未覆盖原因/ }))
  expect(screen.getByText('比较不完整')).toBeVisible()
  expect(screen.getByText('目录中没有撤回订单的接口，比较范围不完整。')).toBeVisible()
  expect(screen.getByText('比较范围不完整，没有可直接补选的接口')).toBeVisible()
  expect(screen.queryByRole('button', { name: /补选接口/ })).not.toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: '查看接口依据' }))
  expect(screen.getByRole('button', { name: /^接口依据/ })).toHaveAttribute('aria-pressed', 'true')
  expect(writes('/candidates/version-2')).toHaveLength(0)
  close()
})

it('shows which interface definition moved and still allows adding it', async () => {
  slot.capabilities!.dependencyGraphEnabled = true
  candidate = makeCandidate([row])
  candidate.interfaceConfig.matchReport = { actions: [
    { actionId: 'create', order: 1, scenarioId: 'order', scenarioTitle: '订单', verb: '创建', object: '订单', required: true,
      material: [], candidates: [], coverage: [{ interfaceId: 'a', fit: 'direct', versionChanged: false, fields: [], quotes: [] }] },
    { actionId: 'export', order: 2, scenarioId: 'order', scenarioTitle: '订单', verb: '导出', object: '订单', required: false,
      material: [], coverage: [], reasonCode: 'version_drift',
      reasonDetail: '命中的接口定义在匹配后已更新，补选会使用当前定义；请确认变更后是否仍覆盖该动作。',
      candidates: [{ interfaceId: 'b', name: '订单明细', method: 'GET', path: '/orders/export', softwareRepositoryName: '订单服务',
        fit: 'semantic', status: 'drifted', recordVersion: 4, matchedRecordVersion: 3 }] },
  ] }
  const { close } = mount()
  fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))
  fireEvent.click(await screen.findByRole('button', { name: /查看匹配明细/ }))
  fireEvent.click(screen.getByRole('button', { name: /^未覆盖原因/ }))
  expect(screen.getByText('定义已更新')).toBeVisible()
  // The drifted interface is named with both versions instead of being silently dropped.
  expect(screen.getByText('定义已更新 v3 → v4')).toBeVisible()
  expect(screen.getByRole('button', { name: '补选接口 订单明细' })).toBeVisible()
  expect(screen.getByText('GET /orders/export · 订单服务')).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: '补选接口 订单明细' }))
  expect(await screen.findByText(/已把「订单明细」补入配置选集，覆盖动作「导出订单」/)).toBeVisible()
  expect(writes('/candidates/version-2')[0].body).toMatchObject({ addInterfaceIds: ['b'] })
  close()
})

it('lists insufficient-evidence assessments and adds one without touching the scenario', async () => {
  slot.capabilities!.dependencyGraphEnabled = true
  candidate = makeCandidate([row])
  candidate.interfaceConfig.matchReport = { actions: [
    { actionId: 'create', order: 1, scenarioId: 'order', scenarioTitle: '订单', verb: '创建', object: '订单', required: true,
      material: [], candidates: [], coverage: [{ interfaceId: 'a', fit: 'direct', versionChanged: false, fields: [], quotes: [] }] },
    { actionId: 'export', order: 2, scenarioId: 'order', scenarioTitle: '订单', verb: '导出', object: '订单', required: false,
      material: [], coverage: [], reasonCode: 'search_incomplete',
      reasonDetail: '目录中没有导出订单的接口。另有 2 条候选评估证据不足，需人工判断。',
      candidates: [
        { interfaceId: 'b', name: '订单明细', method: 'GET', path: '/orders/export', softwareRepositoryName: '订单服务',
          fit: 'possible', status: 'needs_choice' },
        { interfaceId: 'a', name: '退货申请', method: 'GET', path: '/returns', softwareRepositoryName: '订单服务',
          fit: 'semantic', status: 'needs_choice', selected: true }] },
  ] }
  const { close } = mount()
  fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))
  fireEvent.click(await screen.findByRole('button', { name: /查看匹配明细/ }))
  fireEvent.click(screen.getByRole('button', { name: /^未覆盖原因/ }))
  expect(screen.getByText('证据不足 · 可能匹配')).toBeVisible()
  expect(screen.getByText('证据不足 · 语义匹配')).toBeVisible()
  // A selected assessment is judged here, not offered for adding again.
  expect(screen.getByText('已在配置选集，未计入覆盖')).toBeVisible()
  expect(screen.getAllByRole('button', { name: /补选接口/ })).toHaveLength(1)
  fireEvent.click(screen.getByRole('button', { name: '补选接口 订单明细' }))
  expect(await screen.findByText(/已把「订单明细」补入配置选集，动作「导出订单」仍待核验/)).toBeVisible()
  await waitFor(() => expect(writes('/candidates/version-2')).toHaveLength(1))
  expect(writes('/candidates/version-2')[0].body).toMatchObject({ addInterfaceIds: ['b'] })
  expect(candidate?.interfaceConfig.graph?.scenarios[0]?.steps ?? []).toHaveLength(0)
  close()
})

it('names a hit that is no longer bound without offering to add it', async () => {
  slot.capabilities!.dependencyGraphEnabled = true
  candidate = makeCandidate([row])
  candidate.interfaceConfig.matchReport = { actions: [
    { actionId: 'create', order: 1, scenarioId: 'order', scenarioTitle: '订单', verb: '创建', object: '订单', required: true,
      material: [], candidates: [], coverage: [{ interfaceId: 'a', fit: 'direct', versionChanged: false, fields: [], quotes: [] }] },
    { actionId: 'export', order: 2, scenarioId: 'order', scenarioTitle: '订单', verb: '导出', object: '订单', required: false,
      material: [], coverage: [], reasonCode: 'unbound',
      reasonDetail: '命中的接口未绑定到当前仓库或已从接口库移除，无法直接补选。',
      candidates: [{ interfaceId: 'c', name: '查询任务队列', method: 'POST', path: '/tasks/queue',
        softwareRepositoryName: 'zata-dmfr', fit: 'possible', status: 'unbound' }] },
  ] }
  const { close } = mount()
  fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))
  fireEvent.click(await screen.findByRole('button', { name: /查看匹配明细/ }))
  fireEvent.click(screen.getByRole('button', { name: /^未覆盖原因/ }))
  expect(screen.getByText('未绑定仓库')).toBeVisible()
  expect(screen.getByText('未绑定当前仓库')).toBeVisible()
  expect(screen.getByText('查询任务队列')).toBeVisible()
  expect(screen.getByText('POST /tasks/queue · zata-dmfr')).toBeVisible()
  expect(screen.queryByRole('button', { name: /补选接口/ })).not.toBeInTheDocument()
  expect(screen.queryByText('没有可补选的接口')).not.toBeInTheDocument()
  expect(writes('/candidates/version-2')).toHaveLength(0)
  close()
})

it('names the derived candidate when adding an interface from the current version', async () => {
  slot.capabilities!.dependencyGraphEnabled = true
  const adopted = makeCandidate([row])
  adopted.interfaceConfig.matchReport = matchReport()
  slot = { ...slot, candidateId: 'adopted-v1', currentToken: 'adopted-token', interfaceConfig: adopted.interfaceConfig }
  const { close } = mount()
  fireEvent.click(await screen.findByRole('button', { name: /查看匹配明细/ }))
  fireEvent.click(screen.getByRole('button', { name: /^未覆盖原因/ }))
  fireEvent.click(screen.getByRole('button', { name: '补选接口 订单明细' }))
  expect(await screen.findByText(/已派生新候选 version-/)).toBeVisible()
  expect(screen.queryByText(/已更新当前候选/)).not.toBeInTheDocument()
  expect(writes('/candidates/adopted-v1/derive')[0].body).toMatchObject({ addInterfaceIds: ['b'] })
  close()
})

it('keeps execution conditions inside a read-only preflight preview', async () => {
  slot.capabilities!.dependencyGraphEnabled = true
  candidate = makeCandidate()
  candidate.interfaceConfig.matchReport = matchReport()
  candidate.interfaceConfig.graph = { schemaVersion: 'api_dependency_graph/1.0', scenarios: [{
    scenarioId: 'order', title: '订单', targetStepId: 'detail',
    steps: [{ stepId: 'detail', interfaceId: 'a', source: 'manual', evidenceRefs: [] },
      { stepId: 'submit', interfaceId: 'b', source: 'manual', evidenceRefs: [] }],
    dependencies: [{ dependencyId: 'state', fromStepId: 'detail', toStepId: 'submit', kind: 'state', source: 'manual',
      evidenceRefs: [], condition: { pointer: '/status', equals: 'READY' } }],
    inputs: [{ name: 'orderId', stepId: 'detail', toPointer: '/path/id' }],
    businessReviews: [{ stepId: 'submit', constraintId: 'approved', definitionDigest: 'digest', note: '已审批' }],
  }] }
  candidate.interfaceConfig.validation = { scenarios: [{ scenarioId: 'order', status: 'incomplete', executionOrder: [], gaps: [
    { code: 'unverified_business_precondition', stepId: 'submit', constraintId: 'ready', detail: '需要人工复核', verificationMode: 'runtime_state' },
  ] }] }
  const { close } = mount()
  fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))
  fireEvent.click(await screen.findByRole('button', { name: /生成前检查（4 项）/ }))
  const drawer = (await screen.findByText('本阶段不处理')).closest('.ant-drawer') as HTMLElement
  expect(drawer).not.toBeNull()
  expect(within(drawer).getByText('orderId → /path/id')).toBeVisible()
  expect(within(drawer).getByText('/status == "READY"')).toBeVisible()
  expect(within(drawer).getByText('人工说明：已审批')).toBeVisible()
  expect(within(drawer).getByText('需要人工复核')).toBeVisible()
  expect(within(drawer).queryByRole('button', { name: '保存草稿' })).not.toBeInTheDocument()
  expect(within(drawer).getByRole('region', { name: '输入与缺口' })).toBeVisible()
  fireEvent.click(within(drawer).getAllByRole('button', { name: '在图中定位' })[0])
  await waitFor(() => expect(document.querySelector('.ant-drawer-open')).toBeNull())
  expect(await screen.findByRole('button', { name: '移除步骤' })).toBeVisible()
  close()
})

it('locates the precise action when one scene uses an interface twice', async () => {
  slot.capabilities!.dependencyGraphEnabled = true
  candidate = configWithReference('订单', 'first')
  candidate.interfaceConfig.graph!.scenarios[0].steps.push({ stepId: 'second', interfaceId: 'a', source: 'automatic', evidenceRefs: [] })
  const [action] = matchReport().actions
  candidate.interfaceConfig.matchReport = { actions: [
    { ...action, actionId: 'first', scenarioId: 'scene' },
    { ...action, actionId: 'second', scenarioId: 'scene', verb: '再次创建' },
  ] }
  const { close } = mount()
  fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))
  fireEvent.click(await screen.findByRole('button', { name: /查看匹配明细/ }))
  click('定位再次创建订单')
  await waitFor(() => expect(document.querySelector('[data-located="second"]')).toBeVisible())
  close()
})

it.each([true, false])('locates the chosen interface chip when the action step uses another interface (has step: %s)', async hasStep => {
  slot.capabilities!.dependencyGraphEnabled = true
  candidate = configWithReference('多接口覆盖', 'create')
  const config = candidate.interfaceConfig
  config.items.push(manual)
  config.interfaceIds.push('b')
  if (hasStep) config.graph!.scenarios[0].steps.push({ stepId: 'other', interfaceId: 'b', source: 'manual', evidenceRefs: [] })
  const [action] = matchReport().actions
  const [coverage] = action.coverage
  config.matchReport = { actions: [{ ...action, scenarioId: 'scene', coverage: [{ ...coverage, interfaceId: 'b' }, coverage] }] }
  const { close } = mount()
  fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))
  fireEvent.click(await screen.findByRole('button', { name: /查看匹配明细/ }))
  click('定位接口 订单明细')
  if (hasStep) await waitFor(() => expect(document.querySelector('[data-located="other"]')).toBeVisible())
  else {
    const pool = screen.getByRole('region', { name: '接口资源池' })
    await waitFor(() => expect(within(pool).getByRole('button', { name: /^全部选集/ })).toHaveAttribute('aria-pressed', 'true'))
  }
  expect(document.querySelector('[data-located="create"]')).toBeNull()
  fireEvent.click(await screen.findByRole('button', { name: /查看匹配明细/ }))
  click('定位创建订单')
  await waitFor(() => expect(document.querySelector('[data-located="create"]')).toBeVisible())
  close()
})

it('locates the owning scenario when the same interface is reused across two scenarios while preserving interface-level evidence locate', async () => {
  slot.capabilities!.dependencyGraphEnabled = true
  candidate = makeCandidate([row, manual])
  candidate.interfaceConfig.graph = {
    schemaVersion: 'api_dependency_graph/1.0',
    scenarios: [
      {
        scenarioId: 'scene-first', title: '场景一', targetStepId: 'step-first', inputs: [], dependencies: [],
        steps: [{ stepId: 'step-first', interfaceId: 'a', source: 'automatic', evidenceRefs: [] }],
      },
      {
        scenarioId: 'scene-second', title: '场景二', targetStepId: 'step-second', inputs: [], dependencies: [],
        steps: [
          { stepId: 'step-second', interfaceId: 'a', source: 'automatic', evidenceRefs: [] },
          { stepId: 'step-second-b', interfaceId: 'b', source: 'automatic', evidenceRefs: [] },
        ],
      },
    ],
  }
  const [action] = matchReport().actions
  const [coverage] = action.coverage
  candidate.interfaceConfig.matchReport = {
    actions: [
      { ...action, actionId: 'act-1', order: 1, scenarioId: 'scene-first', scenarioTitle: '场景一', verb: '提交', object: '首单', coverage: [coverage] },
      { ...action, actionId: 'act-2', order: 2, scenarioId: 'scene-second', scenarioTitle: '场景二', verb: '复核', object: '次单', coverage: [coverage] },
      {
        ...action, actionId: 'act-3', order: 3, scenarioId: 'scene-second', scenarioTitle: '场景二', verb: '核对', object: '明细',
        coverage: [{ ...coverage, interfaceId: 'missing-in-scene-2' }, { ...coverage, interfaceId: 'b' }],
      },
    ],
  }
  const { close } = mount()
  fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))
  expect(await screen.findByRole('heading', { name: '场景一' })).toBeVisible()

  // Action-level locate switches from scene-first to scene-second even when stepId differs from actionId.
  fireEvent.click(screen.getByRole('button', { name: /查看匹配明细/ }))
  click('定位复核次单')
  await waitFor(() => expect(screen.getByRole('heading', { name: '场景二' })).toBeVisible())
  await waitFor(() => expect(document.querySelector('[data-located="step-second"]')).toBeVisible())

  // Interface-level locate in the evidence tab preserves original semantics (first referencing scenario).
  fireEvent.click(screen.getByRole('button', { name: /查看匹配明细/ }))
  const drawer = await screen.findByRole('dialog', { name: '匹配明细' })
  fireEvent.click(within(drawer).getByRole('button', { name: /^接口依据/ }))
  fireEvent.click(within(drawer).getAllByRole('button', { name: '定位' })[0])
  await waitFor(() => expect(screen.getByRole('heading', { name: '场景一' })).toBeVisible())
  await waitFor(() => expect(document.querySelector('[data-located="step-first"]')).toBeVisible())

  // Covered-action chip for the same interface in scene-second still targets scene-second.
  fireEvent.click(screen.getByRole('button', { name: /查看匹配明细/ }))
  const reopenedDrawer = await screen.findByRole('dialog', { name: '匹配明细' })
  fireEvent.click(within(reopenedDrawer).getByRole('button', { name: /^已覆盖动作/ }))
  const chips = within(reopenedDrawer).getAllByRole('button', { name: '定位接口 退货申请' })
  fireEvent.click(chips[1])
  await waitFor(() => expect(screen.getByRole('heading', { name: '场景二' })).toBeVisible())
  await waitFor(() => expect(document.querySelector('[data-located="step-second"]')).toBeVisible())

  // Multi-interface covered action prefers a covering step in its own scenario before falling back elsewhere.
  fireEvent.click(screen.getByRole('button', { name: /查看匹配明细/ }))
  click('定位核对明细')
  await waitFor(() => expect(screen.getByRole('heading', { name: '场景二' })).toBeVisible())
  await waitFor(() => expect(document.querySelector('[data-located="step-second-b"]')).toBeVisible())
  close()
})

it('describes zero coverage without claiming all actions matched', async () => {
  candidate = makeCandidate()
  candidate.interfaceConfig.matchReport = { actions: matchReport().actions.slice(1) }
  const { close } = mount()
  fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))
  fireEvent.click(await screen.findByRole('button', { name: /查看匹配明细/ }))
  expect(await screen.findByText('暂无已覆盖动作')).toBeVisible()
  close()
})

it('uses a bottom drawer for explicit selection but leaves narrow external locations visible', async () => {
  // antd reports deprecated props through rc-util's console.error (or console.warn when
  // the app opts into soft deprecation), so watch both channels.
  const error = vi.spyOn(console, 'error').mockImplementation(() => undefined)
  const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined)
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: query.includes('900px'), media: query, onchange: null,
    addEventListener: () => undefined, removeEventListener: () => undefined,
    addListener: () => undefined, removeListener: () => undefined, dispatchEvent: () => false,
  }))
  slot.capabilities!.dependencyGraphEnabled = true
  candidate = makeCandidate()
  candidate.interfaceConfig.graph = { schemaVersion: 'api_dependency_graph/1.0', scenarios: [{
    scenarioId: 'order', title: '订单', targetStepId: 'detail', inputs: [{ name: 'orderId', stepId: 'detail', toPointer: '/path/id' }], dependencies: [],
    steps: [{ stepId: 'detail', interfaceId: 'a', source: 'manual', evidenceRefs: [] }],
  }] }
  candidate.interfaceConfig.matchReport = matchReport()
  const { close } = mount()
  fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))
  fireEvent.click(await screen.findByRole('button', { name: /查看匹配明细/ }))
  click('定位创建订单')
  await waitFor(() => expect(document.querySelector('[data-located="detail"]')).toBeVisible())
  expect(screen.queryByRole('button', { name: '移除步骤' })).not.toBeInTheDocument()
  fireEvent.click(await screen.findByRole('button', { name: '退货申请' }))
  const drawer = (await screen.findByRole('button', { name: '移除步骤' })).closest('.ant-drawer') as HTMLElement
  expect(drawer).not.toBeNull()
  expect(within(drawer).getByText('移除步骤')).toBeVisible()
  expect(document.querySelector('.api-dependency-inspector-drawer')).not.toBeNull()
  fireEvent.click(drawer.querySelector('.ant-drawer-close') as HTMLElement)
  await waitFor(() => expect(document.querySelector('.ant-drawer-open')).toBeNull())
  fireEvent.click(screen.getByRole('button', { name: '退货申请' }))
  await waitFor(() => expect(document.querySelector('.ant-drawer-open')).not.toBeNull())
  expect(within(drawer).getByText('移除步骤')).toBeVisible()
  fireEvent.click(drawer.querySelector('.ant-drawer-close') as HTMLElement)
  await waitFor(() => expect(document.querySelector('.ant-drawer-open')).toBeNull())
  click('生成前检查（1 项）')
  fireEvent.click(await screen.findByRole('button', { name: '在图中定位' }))
  await waitFor(() => expect(document.querySelector('[data-located="detail"]')).toBeVisible())
  expect(document.querySelector('.ant-drawer-open')).toBeNull()
  expect(screen.queryByRole('button', { name: '移除步骤' })).not.toBeInTheDocument()
  // antd deprecated Drawer height/width; the warning must not resurface on open or reopen.
  const messages = [...error.mock.calls, ...warn.mock.calls].flat().join(' ')
  expect(messages).not.toContain('`height` is deprecated')
  expect(messages).not.toContain('`width` is deprecated')
  error.mockRestore()
  warn.mockRestore()
  close()
})
