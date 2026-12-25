import { ConfigProvider } from 'antd'
import { MemoryRouter } from 'react-router-dom'
import { interfaceConfigApi } from '../api/interfaceConfig.api'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { parse } from 'yaml'
import { apiCandidateYamlHash } from '../utils/apiCandidateReview'
import { api } from '@/services/api'
import { canNavigateAway } from '@/shared/utils/unsavedChanges'
import { notify } from '@/shared/utils/toast'
import { generationCandidatesApi } from '../api/generationCandidates.api'
import { generationChainApi } from '../api/generationChain.api'
import type { CandidateChainKind, CandidateDetail, CandidateSummary, CurrentStage } from '../api/generationCandidates.contract'
import type { GenerationChainStage } from '../api/generationChain.api'
import { CandidateStageWorkspace } from './CandidateStageWorkspace'
import readableMaterial from '@/domain/requirements/fixtures/readable-material.example.json?raw'
import { parseQuestionRevisionDraft, updateQuestionRevisionDraft } from '../utils/functionalRevision'

vi.mock('@/domain/projects/hooks/useProjectAccess', () => ({ useProjectAccess: () => ({ can: () => true }) }))
vi.mock('@/domain/projects/hooks/useProjectRequirementOptions', () => {
  const none = new Map<string, string>()
  return {
    useProjectRequirementOptions: () => ({ requirementNameMap: none, requirementSprintMap: none, sprintNameMap: none }),
  }
})
let authorization = 'gitlab'
vi.mock('./UiGenerationInputsModal', () => ({
  UiGenerationInputsModal: ({ onSubmit }: { onSubmit: (inputs: unknown) => Promise<unknown> }) =>
    <button onClick={() => void onSubmit({ connectionId: 'llm', instruction: '盘点', gitlabConnectionId: authorization, browserRevision: 'same-browser', functionCaseIds: ['fc-1'], uiSurfaceBrowser: { url: 'https://test.example.test', loginNote: '账号 test，密码 fixture' }, sourceProfileCandidateId: 'profile-a', sourceRepositoryId: 'repo-a', sourceCommitMode: 'profile' }).catch(() => undefined)}>确认 UI 输入</button>,
}))
vi.mock('./RevisionSidePanel', () => ({
  RevisionSidePanel: ({ value, onChange, onAddAttachment, onSubmit, onCancel }: { value: string; onChange: (value: string) => void; onAddAttachment?: (item: { fileId: string; name: string }) => void; onSubmit: (result: { connectionId: string }) => void; onCancel: () => void }) =>
    <div>{parseQuestionRevisionDraft(value) ? <textarea aria-label="补充答复" value={parseQuestionRevisionDraft(value)!.answers[0]} onChange={event => { const draft = parseQuestionRevisionDraft(value)!; onChange(updateQuestionRevisionDraft({ ...draft, answers: [event.target.value, ...draft.answers.slice(1)] })) }} /> : <textarea aria-label="优化指令" value={value} onChange={event => onChange(event.target.value)} />}{onAddAttachment ? <button onClick={() => onAddAttachment({ fileId: 'image', name: 'image.png' })}>添加图片</button> : null}<button onClick={onCancel}>取消优化</button><button onClick={() => onSubmit({ connectionId: 'llm' })}>提交优化</button></div>,
}))
vi.mock('@/shared/components/TextCodeEditor/TextCodeEditor', () => ({
  TextCodeEditor: ({ value, onChange, readOnly, ariaLabel }: { value: string; onChange?: (value: string) => void; readOnly: boolean; ariaLabel: string }) =>
    <textarea aria-label={ariaLabel} value={value} readOnly={readOnly} onChange={event => onChange?.(event.target.value)} />,
}))
vi.mock('@/shared/utils/toast', () => ({
  notify: { success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn() },
}))
vi.mock('../api/generationCandidates.api', () => ({
  generationCandidatesApi: {
    current: vi.fn(), list: vi.fn(), detail: vi.fn(), run: vi.fn(), revise: vi.fn(), checkUiSource: vi.fn(), checkAdoption: vi.fn(), adopt: vi.fn(),
    edit: vi.fn(), derive: vi.fn(), dispose: vi.fn(), previewImport: vi.fn(), importCurrent: vi.fn(),
  },
}))
vi.mock('../api/generationChain.api', () => ({
  generationChainApi: { uiSurfaceElementImport: vi.fn() },
}))

let workspaceInspector: HTMLDivElement
let workspaceInspectorRoot: HTMLDivElement

beforeEach(() => {
  workspaceInspectorRoot = document.createElement('div')
  workspaceInspectorRoot.className = 'gc-inspector'
  workspaceInspector = document.createElement('div')
  workspaceInspectorRoot.append(workspaceInspector)
  document.body.append(workspaceInspectorRoot)
  vi.spyOn(api, 'getLlmConnections').mockResolvedValue({ items: [{ connectionId: 'llm', name: '本人模型', modelId: 'model', status: 'active' }], total: 1 } as never)
})
afterEach(() => {
  cleanup()
  workspaceInspectorRoot.remove()
  document.querySelectorAll('[data-test-inspector]').forEach(element => element.remove())
  document.querySelectorAll('.ant-modal-root').forEach(element => element.remove())
  vi.clearAllMocks(); vi.restoreAllMocks(); vi.unstubAllGlobals()
})
const stage: GenerationChainStage = { stage: 'extracting_text', label: '材料整理', order: 1, state: 'approved',  upstreamStages: [] }
const current: CurrentStage = { stage: 'extracting_text', currentToken: 'current-token', candidateId: 'old', content: 'current body', format: 'text', invalidatedAt: null, invalidatedReason: null, active: false }
const candidate: CandidateSummary = { candidateId: 'candidate-b', snapshotId: 'snapshot-b', candidateToken: 'token-b', currentAttemptId: 'attempt-b', derivedFromCandidateId: null, disposition: 'available', generationMode: 'trial', frozenAt: null, createdBy: 'u', createdAt: '2026-11-20T10:00:00Z', isCurrent: false }
// Stage names come from the server-labelled overview, as the canvas already has it cached.
const STAGE_NAMES: Record<string, string> = {
  requirement_review: '需求评审', extracting_text: '材料整理', historical_requirement_relations: '历史需求关联', historical_test_case_verification: '历史用例核验',
  requirement_analysis: '测试范围风险分析', case_names: '测试点', detailed_cases: '完整用例', interface_extract: '接口配置提取', api_design: '接口用例设计',
  generate: 'API 用例生成', ui_surface: 'UI 元素盘点', ui_design: 'UI 用例设计', ui_yaml: '用例 YAML',
}
function createClient() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  client.setQueryData(['generationChain', 'req', 'overview'], {
    chains: [['requirement_analysis', '需求分析'], ['function', '功能测试'], ['api', 'API 测试'], ['ui', 'UI 测试']].map(([kind, label]) => ({
      kind, label, configured: true, pendingCandidateCount: 0,
      stages: Object.entries(STAGE_NAMES).map(([name, text], order) => ({ stage: name, label: text, order, state: 'approved', upstreamStages: [] })),
    })),
  })
  return client
}

function setup(overrides: Partial<CurrentStage> = {}, workspaceStage = stage, workspaceKind: CandidateChainKind = 'requirement_analysis', initialCandidate?: CandidateDetail) {
  vi.mocked(generationCandidatesApi.current).mockResolvedValue({ ...current, ...overrides })
  vi.mocked(generationCandidatesApi.list).mockResolvedValue({ items: [candidate], total: 1, page: 1, pageSize: 20 })
  vi.mocked(generationCandidatesApi.detail).mockResolvedValue(initialCandidate ?? { ...candidate, content: 'candidate body', format: 'text' })
  const client = createClient()
  const onClose = vi.fn()
  render(<MemoryRouter><QueryClientProvider client={client}><CandidateStageWorkspace requirementId="req" projectId="project" kind={workspaceKind} stage={workspaceStage} initialCandidateId={initialCandidate?.candidateId} open inspectorContainer={workspaceInspector} inspectorActionContainer={workspaceInspector} onClose={onClose} /></QueryClientProvider></MemoryRouter>)
  return { client, onClose }
}

async function findGenerateDialog() {
  const title = await screen.findByText(/^生成新版本 · /, { selector: '.ant-modal-title' })
  return title.closest('[role="dialog"]') as HTMLElement
}

it('keeps the adopted content visible during generation and separately lists candidates', async () => {
  setup({ active: true })
  expect(await screen.findByDisplayValue('current body')).toBeInTheDocument()
  expect(await screen.findByText('本次运行 · 完成后显示为候选')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: '生成新版本' })).toBeDisabled()
  fireEvent.click(await screen.findByRole('button', { name: /候选 candidat/ }))
  expect(await screen.findByDisplayValue('candidate body')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: '另生成版本' })).toBeDisabled()
})

it('shows the adopted candidate in the current card', async () => {
  const adopted = { ...candidate, candidateId: 'adopted-1', isCurrent: true }
  vi.mocked(generationCandidatesApi.current).mockResolvedValue({ ...current, candidateId: 'adopted-1' })
  vi.mocked(generationCandidatesApi.list).mockResolvedValue({ items: [adopted, candidate], total: 2, page: 1, pageSize: 20 })
  const client = createClient()
  render(<MemoryRouter><QueryClientProvider client={client}><CandidateStageWorkspace requirementId="req" projectId="project" kind="requirement_analysis" stage={stage} open inspectorContainer={workspaceInspector} inspectorActionContainer={workspaceInspector} onClose={() => {}} /></QueryClientProvider></MemoryRouter>)
  const currentCard = await screen.findByRole('region', { name: '当前查看' })
  await waitFor(() => expect(currentCard).toHaveTextContent('adopted-'))
  expect(currentCard).toHaveTextContent('当前采用')
  expect(currentCard).toHaveTextContent('当前采用内容')
  expect(screen.queryByRole('button', { name: '查看当前内容' })).not.toBeInTheDocument()
  const candidateBar = await screen.findByRole('group', { name: '选择候选版本' })
  expect(candidateBar).not.toHaveTextContent('已采用')
  expect(candidateBar).toHaveTextContent('候选 candidat')
  expect(screen.queryByRole('button', { name: /候选 adopted/ })).not.toBeInTheDocument()
  expect(await screen.findByDisplayValue('current body')).toBeInTheDocument()
})

it('refreshes candidates when a running attempt completes', async () => {
  const next = { ...candidate, candidateId: 'new-result', currentAttemptId: 'new-attempt' }
  vi.mocked(generationCandidatesApi.list)
    .mockResolvedValueOnce({ items: [], total: 0, page: 1, pageSize: 20 })
    .mockResolvedValue({ items: [next], total: 1, page: 1, pageSize: 20 })
  vi.mocked(generationCandidatesApi.current).mockResolvedValue({ ...current, active: true })
  const client = createClient()
  render(<MemoryRouter><QueryClientProvider client={client}><CandidateStageWorkspace requirementId="req" projectId="project" kind="requirement_analysis" stage={stage} open inspectorContainer={workspaceInspector} inspectorActionContainer={workspaceInspector} onClose={() => {}} /></QueryClientProvider></MemoryRouter>)
  expect(await screen.findByText('本次运行 · 完成后显示为候选')).toBeInTheDocument()
  expect(screen.queryByText('暂无其他候选，生成后会显示在这里。')).not.toBeInTheDocument()
  act(() => client.setQueryData(['candidateWorkflow', 'req', 'requirement_analysis', 'extracting_text', 'current'], { ...current, active: false }))
  expect(await screen.findByRole('button', { name: /候选 new-resu/ })).toBeInTheDocument()
  expect(screen.queryByText('本次运行 · 完成后显示为候选')).not.toBeInTheDocument()
  expect(screen.getByDisplayValue('current body')).toBeInTheDocument()
  expect(generationCandidatesApi.list).toHaveBeenCalledTimes(2)
})

it('places the generation action after the latest activity', async () => {
  setup()
  const recent = await screen.findByRole('region', { name: '最近生成' })
  const generation = screen.getByRole('region', { name: '生成新版本' })
  expect(recent.compareDocumentPosition(generation) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
})

it('allows a new run while an existing candidate is awaiting a decision', async () => {
  setup()
  vi.mocked(generationCandidatesApi.run).mockResolvedValue({ requestId: 'request', attemptId: 'next', replayed: false })
  expect(await screen.findByRole('button', { name: /候选 candidat/ })).toBeInTheDocument()
  expect(screen.queryByRole('combobox', { name: /选择 .* 来源/ })).not.toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: '生成新版本' }))
  const dialog = await findGenerateDialog()
  expect(generationCandidatesApi.run).not.toHaveBeenCalled()
  const confirm = within(dialog).getByRole('button', { name: '开始生成' })
  await waitFor(() => expect(confirm).toBeEnabled())
  fireEvent.click(confirm)
  await waitFor(() => expect(generationCandidatesApi.run).toHaveBeenCalledWith(
    'req', 'requirement_analysis', 'extracting_text', expect.objectContaining({ generationMode: 'current' }),
  ))
})

it('shows the adopted material visually and can switch to its raw content', async () => {
  setup({ content: readableMaterial, format: 'json' })
  expect(await screen.findByRole('region', { name: '材料整理结果' })).toBeInTheDocument()
  fireEvent.click(screen.getByRole('radio', { name: 'JSON' }))
  const rawEditor = screen.getByLabelText('当前内容') as HTMLTextAreaElement
  expect(rawEditor.closest('.gc-reading-body > .gc-artifact-scroll.is-raw')).toBeInTheDocument()
  expect(JSON.parse(rawEditor.value)).toEqual(JSON.parse(readableMaterial))
})

it('shows historical relation candidates and adopted results as a visual reading that can switch to JSON', async () => {
  const content = JSON.stringify({ schemaVersion: '0.1', requirementId: 'req', materialSnapshotId: 'material', artifactType: 'historical_requirement_relation_analysis', relations: [], openQuestions: [] }, null, 2)
  setup({ stage: 'historical_requirement_relations', content, format: 'json' }, { ...stage, stage: 'historical_requirement_relations', label: '历史需求关联' })
  vi.mocked(generationCandidatesApi.detail).mockResolvedValue({ ...candidate, content, format: 'json' })

  expect(await screen.findByRole('complementary', { name: '历史需求关联导航' })).toBeInTheDocument()
  expect(screen.queryByRole('textbox', { name: '当前内容' })).not.toBeInTheDocument()
  expect(screen.getByRole('region', { name: '当前查看' })).toHaveTextContent('0 条关联')
  fireEvent.click(screen.getByRole('radio', { name: 'JSON' }))
  expect((screen.getByRole('textbox', { name: '当前内容' }) as HTMLTextAreaElement).value).toBe(content)
  fireEvent.click(await screen.findByRole('button', { name: /候选 candidat/ }))
  expect(await screen.findByRole('textbox', { name: '候选内容' })).toHaveValue(content)
  fireEvent.click(screen.getByRole('radio', { name: '可视化' }))
  expect(await screen.findByRole('complementary', { name: '历史需求关联导航' })).toBeInTheDocument()
  expect(screen.getByRole('button', { name: '采用' })).toBeEnabled()
})

it('shows historical test case verification candidates and adopted results as a visual reading that can switch to JSON', async () => {
  const content = JSON.stringify({ schemaVersion: '0.1', requirementId: 'req', materialSnapshotId: 'material', artifactType: 'historical_test_case_verification_result', impactResultId: 'impact-result', batches: [] }, null, 2)
  vi.spyOn(api, 'getProjectFunctionTestSuites').mockResolvedValue({ items: [], total: 0 } as never)
  setup({ stage: 'historical_test_case_verification', content, format: 'json' }, { ...stage, stage: 'historical_test_case_verification', label: '历史用例核验' })
  vi.mocked(generationCandidatesApi.detail).mockResolvedValue({ ...candidate, content, format: 'json' })

  expect(await screen.findByRole('complementary', { name: '历史用例核验导航' })).toBeInTheDocument()
  expect(screen.queryByRole('textbox', { name: '当前内容' })).not.toBeInTheDocument()
  expect(screen.getByRole('region', { name: '当前查看' })).toHaveTextContent('0 条待维护用例')
  fireEvent.click(screen.getByRole('radio', { name: 'JSON' }))
  expect((screen.getByRole('textbox', { name: '当前内容' }) as HTMLTextAreaElement).value).toBe(content)
  fireEvent.click(await screen.findByRole('button', { name: /候选 candidat/ }))
  expect(await screen.findByRole('textbox', { name: '候选内容' })).toHaveValue(content)
  fireEvent.click(screen.getByRole('radio', { name: '可视化' }))
  expect(await screen.findByRole('complementary', { name: '历史用例核验导航' })).toBeInTheDocument()
  expect(screen.getByRole('button', { name: '采用' })).toBeEnabled()
})

it('lets historical test case verification fill the canvas reading pane edge to edge', async () => {
  const verificationStage: GenerationChainStage = { ...stage, stage: 'historical_test_case_verification', label: '历史用例核验' }
  vi.spyOn(api, 'getProjectFunctionTestSuites').mockResolvedValue({ items: [], total: 0 } as never)
  vi.mocked(generationCandidatesApi.current).mockResolvedValue({ ...current, stage: verificationStage.stage, content: JSON.stringify({ batches: [] }), format: 'json' })
  vi.mocked(generationCandidatesApi.list).mockResolvedValue({ items: [], total: 0, page: 1, pageSize: 20 })
  const client = createClient()
  const inspector = document.createElement('div')
  render(<MemoryRouter><QueryClientProvider client={client}><CandidateStageWorkspace requirementId="req" projectId="project" kind="requirement_analysis" stage={verificationStage} open
    inspectorContainer={inspector} inspectorActionContainer={inspector} onClose={() => {}} /></QueryClientProvider></MemoryRouter>)

  const rail = await screen.findByRole('complementary', { name: '历史用例核验导航' })
  expect(rail.closest('.p-0')).toBeInTheDocument()
  expect(rail.closest('.p-4')).toBeNull()
})

it.each([
  ['api', 'interface_extract', '接口配置提取', JSON.stringify({ login: { method: 'POST', path: '/v1/login', headers: { 'Content-Type': 'application/json' }, json: { name: 'string' }, response: { code: 'integer' } } }), '/v1/login'],
  ['api', 'api_design', '接口用例设计', JSON.stringify({ schemaVersion: 'api_test_design/1.0', interfaces: { get_task: { method: 'GET', path: '/tasks', cases: [{ id: 'c1', title: '查询任务', category: 'positive', priority: 'P0', intent: '查询任务', basis: { kind: 'positive', section: '', field: '', constraint: '' }, patch: {}, expected: { statusClass: '2xx', assertions: [] } }], uncovered: [] } } }), '查询任务'],
  ['api', 'generate', 'API 用例生成', '- name: 查询任务\n  method: GET\n  path: /api/tasks\n', '查询任务'],
  ['ui', 'ui_surface', 'UI 元素盘点', JSON.stringify({ schemaVersion: 'ui_test_surface/1.0', pages: [{ pageId: 'page', title: '数据检索', route: '/search' }], controls: [], unknowns: [], interactions: [] }), '数据检索'],
  ['ui', 'ui_design', 'UI 用例设计', JSON.stringify({ schemaVersion: 'ui_test_scenarios/2.0', cases: [{ caseId: 'case-1', name: '验证搜索', goal: '搜索', coverage: 'full', sourceTitle: '验证搜索', preconditions: [], limitations: [], steps: [] }], capabilities: { assertions: [], operations: [] } }), '验证搜索'],
  ['ui', 'ui_yaml', '用例 YAML', '- name: 验证搜索\n  enabled: true\n  stepsJson:\n    - orderNo: 1\n      stepName: 打开页面\n      keyword: open\n', '验证搜索'],
] as const)('renders %s stage %s in the candidate workspace', async (kind, stageName, label, body, expected) => {
  const visualStage: GenerationChainStage = { ...stage, stage: stageName, label, upstreamStages: [] }
  const format = body.trimStart().startsWith('{') || body.trimStart().startsWith('[') ? 'json' : 'yaml'
  vi.mocked(generationCandidatesApi.current).mockResolvedValue({ ...current, stage: stageName, content: body, format })
  vi.mocked(generationCandidatesApi.list).mockResolvedValue({ items: [], total: 0, page: 1, pageSize: 20 })
  const client = createClient()
  render(<MemoryRouter><QueryClientProvider client={client}><CandidateStageWorkspace requirementId="req" projectId="project" kind={kind} stage={visualStage} open inspectorContainer={workspaceInspector} inspectorActionContainer={workspaceInspector} onClose={() => {}} /></QueryClientProvider></MemoryRouter>)
  expect((await screen.findAllByText(expected)).length).toBeGreaterThan(0)
  fireEvent.click(screen.getByRole('radio', { name: format === 'yaml' ? 'YAML' : 'JSON' }))
  if (stageName === 'generate') {
    expect(screen.queryByLabelText('当前内容')).not.toBeInTheDocument()
    expect(parse((screen.getByLabelText('当前用例 YAML') as HTMLTextAreaElement).value)).toEqual({ cases: parse(body) })
    return
  }
  const raw = (screen.getByLabelText('当前内容') as HTMLTextAreaElement).value
  if (body.startsWith('{')) expect(JSON.parse(raw)).toEqual(JSON.parse(body))
  else expect(raw.trim()).toBe(body.trim())
})

it('最终 API 候选只读时使用唯一切换，在 YAML 改选时按源用例更新，编辑仍读取整份产物', async () => {
  const apiStage: GenerationChainStage = { ...stage, stage: 'generate', label: 'API 用例生成' }
  const body = [
    'cases:',
    '  - { name: 任务-反向-缺少认证头, orderNo: 2, method: GET, urlTemplate: "/tasks/{id}", response: {} }',
    '  - name: 任务-正向-全参数',
    '    orderNo: 1',
    '    method: GET',
    '    urlTemplate: "/tasks/{id}"',
    '    headers: { Authorization: "Bearer {{token}}" }',
    '    query: { enabled: false, page: 0, unknown: null, empty: "" }',
    '    legacy: [{ threshold: 4, extra: [false, null] }]',
  ].join('\n')
  setup({}, apiStage, 'api', { ...candidate, content: body, format: 'yaml' })
  const rail = await screen.findByRole('complementary', { name: '接口与用例' })
  expect(rail).toHaveTextContent('1 个接口 · 2 条用例')
  expect(screen.getAllByRole('radio', { name: '可视化' })).toHaveLength(1)
  fireEvent.keyDown(screen.getByRole('radiogroup', { name: '用例详情视图' }), { key: 'ArrowRight' })
  const editor = screen.getByRole('textbox', { name: '当前用例 YAML' }) as HTMLTextAreaElement
  expect(editor).toHaveAttribute('readonly')
  expect(parse(editor.value)).toEqual({ cases: [parse(body).cases[1]] })
  fireEvent.click(within(rail).getByRole('button', { name: '任务-反向-缺少认证头' }))
  expect(screen.getByRole('radio', { name: 'YAML' })).toBeChecked()
  expect(parse(editor.value)).toEqual({ cases: [parse(body).cases[0]] })
  fireEvent.click(await screen.findByRole('button', { name: '编辑' }))
  expect(screen.queryByRole('textbox', { name: '当前用例 YAML' })).not.toBeInTheDocument()
  expect(screen.getByRole('textbox', { name: '候选内容' })).toHaveValue(body)
  expect(screen.getByRole('textbox', { name: '候选内容' })).not.toHaveAttribute('readonly')
})

it('无法解析的最终 API 候选回退到整份只读原文', async () => {
  const apiStage: GenerationChainStage = { ...stage, stage: 'generate', label: 'API 用例生成' }
  const body = 'cases: [unclosed'
  setup({}, apiStage, 'api', { ...candidate, content: body, format: 'yaml' })
  expect(await screen.findByRole('textbox', { name: '候选内容' })).toHaveValue(body)
  expect(screen.getByRole('textbox', { name: '候选内容' })).toHaveAttribute('readonly')
  expect(screen.queryByRole('radiogroup', { name: '用例详情视图' })).not.toBeInTheDocument()
})

it('同一候选与正文仍需验证映射摘要，旧候选响应不能归并不同路由', async () => {
  const apiStage: GenerationChainStage = { ...stage, stage: 'generate', label: 'API 用例生成' }
  const body = `cases:
- { name: 任务-正向-读取, orderNo: 1, method: GET, urlTemplate: "/task/{id}" }
- { name: 任务-反向-路径, orderNo: 2, method: GET, urlTemplate: "/task/0" }`
  const original = { ...candidate, content: body, format: 'yaml' }
  const source = {
    contentHash: await apiCandidateYamlHash(body), coverageGaps: [],
    cases: [1, 2].map(caseOrderNo => ({ caseOrderNo, interfaceId: 'task', recordVersion: 1, actionIds: [] })),
  }
  const { client } = setup({}, apiStage, 'api', original)
  const rail = () => screen.getByRole('complementary', { name: '接口与用例' })
  await screen.findByRole('complementary', { name: '接口与用例' })
  const publish = (detail: CandidateDetail) => act(() => {
    client.setQueryData(['candidateWorkflow', 'req', 'api', 'generate', 'detail', original.candidateId], detail)
  })
  expect(rail()).toHaveTextContent('2 个接口 · 2 条用例')
  publish({ ...original, apiMatchCaseSources: source })
  await waitFor(() => expect(rail()).toHaveTextContent('1 个接口 · 2 条用例'))
  publish({ ...original, apiMatchCaseSources: { ...source, contentHash: 'sha256:old' } })
  await waitFor(() => expect(rail()).toHaveTextContent('2 个接口 · 2 条用例'))
  publish({ ...original, apiMatchCaseSources: source })
  await waitFor(() => expect(rail()).toHaveTextContent('1 个接口 · 2 条用例'))
  publish({ ...original, candidateId: 'previous-candidate', apiMatchCaseSources: source })
  await waitFor(() => expect(rail()).toHaveTextContent('2 个接口 · 2 条用例'))
  publish({ ...original, content: body + '\n# changed', apiMatchCaseSources: source })
  await waitFor(() => expect(rail()).toHaveTextContent('2 个接口 · 2 条用例'))
})

it.each([
  ['requirement_analysis', '测试范围风险分析', { schemaVersion: '2.0', nonTestableBlocks: [], artifactType: 'test_scope_impact_risk', testObjects: [{ id: 'TO1', entries: ['导出页'], exclusions: [], name: '导出转换数据', type: '功能', description: '选择类型导出', sourceBlockIds: ['b1'], basisStatus: 'confirmed' }], impactAreas: [], risks: [], openQuestions: [] }, '导出转换数据'],
  ['case_names', '测试点', { artifactType: 'traceable_test_points', schemaVersion: '2.0', reviewStatus: 'independent_reviewed', testPoints: [{ id: 'tp-1', module: '导出', dimension: '功能场景', title: '验证导出成功', entry: '导出页', precondition: '已登录', assertions: [{ id: 'tp-1.a1', check: '生成文件', materialBlockIds: ['b1'] }], materialBlockIds: ['b1'] }] }, '功能场景'],
  ['detailed_cases', '完整用例', { cases: [{ case_module: '导出', case_name: '导出成功', priority: 'P0', steps: '1. 点击导出', expected: '成功' }] }, '导出'],
] as const)('renders functional stage %s in the candidate workspace', async (stageName, label, artifact, expected) => {
  const functionalStage: GenerationChainStage = { ...stage, stage: stageName, label, upstreamStages: [] }
  vi.mocked(generationCandidatesApi.current).mockResolvedValue({ ...current, stage: stageName, content: JSON.stringify(artifact), format: 'json' })
  vi.mocked(generationCandidatesApi.list).mockResolvedValue({ items: [], total: 0, page: 1, pageSize: 20 })
  const client = createClient()
  render(<MemoryRouter><QueryClientProvider client={client}><CandidateStageWorkspace requirementId="req" projectId="project" kind="function" stage={functionalStage} open inspectorContainer={workspaceInspector} inspectorActionContainer={workspaceInspector} onClose={() => {}} /></QueryClientProvider></MemoryRouter>)
  expect((await screen.findAllByText(expected)).length).toBeGreaterThan(0)
})

it('lets scope analysis fill the canvas reading pane edge to edge', async () => {
  const scopeStage: GenerationChainStage = { ...stage, stage: 'requirement_analysis', label: '测试范围风险分析', upstreamStages: [] }
  const artifact = {
    schemaVersion: '2.0', nonTestableBlocks: [], artifactType: 'test_scope_impact_risk',
    testObjects: [{ id: 'TO1', entries: ['导出页'], exclusions: [], name: '导出转换数据', type: '功能', description: '选择类型导出', sourceBlockIds: ['b1'], basisStatus: 'confirmed' }],
    impactAreas: [], risks: [], openQuestions: [],
  }
  vi.mocked(generationCandidatesApi.current).mockResolvedValue({ ...current, stage: 'requirement_analysis', content: JSON.stringify(artifact), format: 'json' })
  vi.mocked(generationCandidatesApi.list).mockResolvedValue({ items: [], total: 0, page: 1, pageSize: 20 })
  const client = createClient()
  const inspector = document.createElement('div')
  render(<MemoryRouter><QueryClientProvider client={client}><CandidateStageWorkspace requirementId="req" projectId="project" kind="function" stage={scopeStage} open
    inspectorContainer={inspector} inspectorActionContainer={inspector} onClose={() => {}} /></QueryClientProvider></MemoryRouter>)

  const detail = await screen.findByRole('region', { name: '测试对象详情' })
  const root = detail.closest('.testScopeRoot')
  expect(root?.closest('.p-0')).toBeInTheDocument()
  expect(root?.closest('.p-4')).toBeNull()
})

it('does not offer a next-stage action for a final candidate', async () => {
  const final: GenerationChainStage = { ...stage, stage: 'generate', label: 'API 用例生成', upstreamStages: [] }
  vi.mocked(generationCandidatesApi.current).mockResolvedValue(current)
  vi.mocked(generationCandidatesApi.list).mockResolvedValue({ items: [candidate], total: 1, page: 1, pageSize: 20 })
  vi.mocked(generationCandidatesApi.detail).mockResolvedValue({ ...candidate, content: 'name: example', format: 'yaml' })
  const client = createClient()
  render(<MemoryRouter><QueryClientProvider client={client}><CandidateStageWorkspace requirementId="req" projectId="project" kind="api" stage={final} open inspectorContainer={workspaceInspector} inspectorActionContainer={workspaceInspector} onClose={() => {}} /></QueryClientProvider></MemoryRouter>)
  fireEvent.click(await screen.findByRole('button', { name: /候选 candidat/ }))
  expect(await screen.findByRole('button', { name: '采用' })).toBeEnabled()
  fireEvent.click(await screen.findByRole('button', { name: '更多操作' }))
  expect(screen.queryByRole('menuitem', { name: '采用并生成下一阶段' })).not.toBeInTheDocument()
})

it('shows the frozen source selection for the selected current content or candidate', async () => {
  const downstream: GenerationChainStage = { ...stage, stage: 'case_names', label: '测试点', upstreamStages: ['requirement_analysis'] }
  vi.mocked(generationCandidatesApi.current).mockResolvedValue({
    ...current, stage: 'case_names',
    sourceTrace: [{ chainKind: 'function', stage: 'requirement_analysis', sourceKind: 'current', candidateId: 'current-source', snapshotId: 'snapshot-current' }],
  })
  vi.mocked(generationCandidatesApi.list).mockResolvedValue({ items: [candidate], total: 1, page: 1, pageSize: 20 })
  vi.mocked(generationCandidatesApi.detail).mockResolvedValue({
    ...candidate, content: 'candidate body', format: 'text',
    sourceTrace: [{ chainKind: 'function', stage: 'requirement_analysis', sourceKind: 'candidate', candidateId: 'candidate-source', snapshotId: 'snapshot-candidate' }],
  })
  const client = createClient()
  render(<MemoryRouter><QueryClientProvider client={client}><CandidateStageWorkspace requirementId="req" projectId="project" kind="function" stage={downstream} open inspectorContainer={workspaceInspector} inspectorActionContainer={workspaceInspector} onClose={() => {}} /></QueryClientProvider></MemoryRouter>)
  expect(await screen.findByTitle(/当前采用内容 current-source/)).toBeInTheDocument()
  fireEvent.click(await screen.findByRole('button', { name: /候选 candidat/ }))
  expect(await screen.findByTitle(/候选 candidate-source/)).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: '查看当前内容' }))
  expect(await screen.findByTitle(/当前采用内容 current-source/)).toBeInTheDocument()
})

it('shows the requirement material as the source for a first stage', async () => {
  setup()
  expect((await screen.findAllByText('需求材料')).length).toBeGreaterThan(0)
  expect(screen.getByText('基于')).toBeInTheDocument()
})

it('marks an invalidated current item as needing an update', async () => {
  setup({ invalidatedAt: '2026-11-20T10:00:00Z', invalidatedReason: '历史来源需要重新核验' })
  expect(await screen.findByText('已采用 · 待更新')).toBeInTheDocument()
  expect(screen.getByText('历史来源需要重新核验')).toBeInTheDocument()
})

it('shows the frozen basis without an upstream alignment row or current generation mode', async () => {
  setup({
    candidateId: 'adopted-1',
    basisSources: [
      { chainKind: 'requirement_analysis', stage: 'extracting_text', sourceKind: 'current', candidateId: 'material-old-source', snapshotId: 'snapshot-old', direct: true },
      { chainKind: 'function', stage: 'requirement_analysis', sourceKind: 'current', candidateId: 'analysis-old-source', snapshotId: 'snapshot-analysis', direct: true },
    ],
  })
  expect(await screen.findByText(/材料整理 material/)).toBeInTheDocument()
  expect(screen.getByText('依据')).toBeInTheDocument()
  expect(screen.queryByText('上游对齐')).not.toBeInTheDocument()
  expect(screen.queryByText('生成方式')).not.toBeInTheDocument()
  expect(screen.getByTitle(/候选 material-old-source · 快照 snapshot-old/)).toBeInTheDocument()
  expect(screen.getByDisplayValue('current body')).toBeInTheDocument()
})

it('names basis stages from the server overview, including stages added after the client shipped', async () => {
  setup({
    candidateId: 'adopted-1',
    basisSources: [
      { chainKind: 'requirement_analysis', stage: 'historical_requirement_relations', sourceKind: 'current', candidateId: 'history-source', snapshotId: 'snapshot-history', direct: true },
      { chainKind: 'api', stage: 'api_design', sourceKind: 'current', candidateId: 'design-source', snapshotId: 'snapshot-design', direct: true },
    ],
  })
  expect(await screen.findByText(/历史需求关联 history- · 接口用例设计 design-/)).toBeInTheDocument()
})

it('checks adoption and explains a concurrent change without adopting', async () => {
  setup()
  vi.mocked(generationCandidatesApi.checkAdoption).mockResolvedValue({ canAdopt: false, lineageHash: 'lineage', blockingSources: [{ chainKind: 'requirement_analysis', stage: 'extracting_text', reason: 'concurrent_change' }] })
  fireEvent.click(await screen.findByRole('button', { name: /候选 candidat/ }))
  fireEvent.click(await screen.findByRole('button', { name: '采用' }))
  expect(await screen.findByText('材料整理：内容或来源已变化，请刷新后重试')).toBeInTheDocument()
  expect(generationCandidatesApi.adopt).not.toHaveBeenCalled()
})

it('adopts a candidate whose frozen basis uses an upstream no longer selected', async () => {
  setup({
    candidateId: 'adopted-1',
    basisSources: [{ chainKind: 'requirement_analysis', stage: 'extracting_text', sourceKind: 'current', candidateId: 'material-old-source', snapshotId: 'snapshot-old', direct: true }],
  })
  vi.mocked(generationCandidatesApi.checkAdoption).mockResolvedValue({ canAdopt: true, lineageHash: 'lineage', blockingSources: [] })
  vi.mocked(generationCandidatesApi.adopt).mockResolvedValue({ requestId: 'request', candidateId: 'candidate-b', contentToken: 'token-new', replayed: false })
  fireEvent.click(await screen.findByRole('button', { name: /候选 candidat/ }))
  fireEvent.click(await screen.findByRole('button', { name: '采用' }))
  await waitFor(() => expect(generationCandidatesApi.adopt).toHaveBeenCalled())
})

it('rejects a candidate while retaining the adopted content', async () => {
  setup()
  vi.mocked(generationCandidatesApi.dispose).mockResolvedValue({ requestId: 'request', candidateId: 'candidate-b', candidateToken: 'new-token', disposition: 'rejected' })
  fireEvent.click(await screen.findByRole('button', { name: /候选 candidat/ }))
  fireEvent.click(await screen.findByRole('button', { name: '更多操作' }))
  fireEvent.click(await screen.findByRole('menuitem', { name: '拒绝候选' }))
  fireEvent.click(await screen.findByRole('button', { name: /确\s*定|OK/ }))
  await waitFor(() => expect(generationCandidatesApi.dispose).toHaveBeenCalledWith(
    'req', 'requirement_analysis', 'extracting_text', 'candidate-b',
    expect.objectContaining({ action: 'reject', expectedCandidateToken: 'token-b' }),
  ))
  expect(await screen.findByDisplayValue('current body')).toBeInTheDocument()
})

it('deletes a candidate and returns to the adopted content', async () => {
  setup()
  vi.mocked(generationCandidatesApi.dispose).mockResolvedValue({ requestId: 'request', candidateId: 'candidate-b', candidateToken: null, disposition: 'deleted' })
  fireEvent.click(await screen.findByRole('button', { name: /候选 candidat/ }))
  fireEvent.click(await screen.findByRole('button', { name: '更多操作' }))
  fireEvent.click(await screen.findByRole('menuitem', { name: '删除候选' }))
  fireEvent.click(await screen.findByRole('button', { name: /确\s*定|OK/ }))
  await waitFor(() => expect(generationCandidatesApi.dispose).toHaveBeenCalledWith(
    'req', 'requirement_analysis', 'extracting_text', 'candidate-b',
    expect.objectContaining({ action: 'delete', expectedCandidateToken: 'token-b' }),
  ))
  expect(await screen.findByDisplayValue('current body')).toBeInTheDocument()
})

it('deletes a rejected candidate with its post-rejection token and offers no rejection', async () => {
  const rejected = { ...candidate, disposition: 'rejected' as const, candidateToken: 'token-after-rejection' }
  vi.mocked(generationCandidatesApi.current).mockResolvedValue(current)
  vi.mocked(generationCandidatesApi.list).mockResolvedValue({ items: [rejected], total: 1, page: 1, pageSize: 20 })
  vi.mocked(generationCandidatesApi.detail).mockResolvedValue({ ...rejected, content: 'candidate body', format: 'text' })
  vi.mocked(generationCandidatesApi.dispose).mockResolvedValue({ requestId: 'request', candidateId: 'candidate-b', candidateToken: null, disposition: 'deleted' })
  render(<MemoryRouter><QueryClientProvider client={createClient()}><CandidateStageWorkspace requirementId="req" projectId="project" kind="requirement_analysis" stage={stage} open inspectorContainer={workspaceInspector} inspectorActionContainer={workspaceInspector} onClose={() => {}} /></QueryClientProvider></MemoryRouter>)
  fireEvent.click(await screen.findByRole('button', { name: /候选 candidat/ }))
  fireEvent.click(await screen.findByRole('button', { name: /更多操作/ }))
  expect(await screen.findByRole('menuitem', { name: '删除候选' })).toBeInTheDocument()
  expect(screen.queryByRole('menuitem', { name: '拒绝候选' })).not.toBeInTheDocument()
  fireEvent.click(screen.getByRole('menuitem', { name: '删除候选' }))
  fireEvent.click(await screen.findByRole('button', { name: /确\s*定|OK/ }))
  await waitFor(() => expect(generationCandidatesApi.dispose).toHaveBeenCalledWith(
    'req', 'requirement_analysis', 'extracting_text', 'candidate-b',
    expect.objectContaining({ action: 'delete', expectedCandidateToken: 'token-after-rejection' }),
  ))
  expect(await screen.findByDisplayValue('current body')).toBeInTheDocument()
})

it('submits revision of the selected candidate with its uploaded images', async () => {
  setup()
  vi.mocked(generationCandidatesApi.revise).mockResolvedValue({ requestId: 'r', attemptId: 'next', replayed: false })
  fireEvent.click(await screen.findByRole('button', { name: /候选 candidat/ }))
  fireEvent.click(await screen.findByRole('button', { name: '继续优化' }))
  fireEvent.change(screen.getByRole('textbox', { name: '优化指令' }), { target: { value: '按截图补充' } })
  fireEvent.click(screen.getByRole('button', { name: '添加图片' }))
  fireEvent.click(screen.getByRole('button', { name: '提交优化' }))
  await waitFor(() => expect(notify.success).toHaveBeenCalledWith({ title: '已开始优化', description: '将生成新候选；原候选和当前内容会保留。' }))
  expect(generationCandidatesApi.revise).toHaveBeenCalledWith('req', 'requirement_analysis', 'extracting_text', 'candidate-b', expect.objectContaining({
    expectedCandidateToken: 'token-b', expectedAttemptId: 'attempt-b', connectionId: 'llm', instruction: '按截图补充', attachmentFileIds: ['image'],
  }))
})

it('opens revision in the right rail instead of below the reading body', async () => {
  setup()
  fireEvent.click(await screen.findByRole('button', { name: /候选 candidat/ }))
  fireEvent.click(await screen.findByRole('button', { name: '继续优化' }))
  const input = screen.getByRole('textbox', { name: '优化指令' })
  const overlay = document.querySelector('.revision-rail-overlay')
  expect(overlay).not.toBeNull()
  expect(overlay).toHaveFocus()
  expect(overlay?.contains(input)).toBe(true)
  expect(input.closest('.gc-inspector')).toBe(workspaceInspectorRoot)
  fireEvent.click(screen.getByRole('button', { name: '取消优化' }))
  expect(document.querySelector('.revision-rail-overlay')).toBeNull()
  expect(await screen.findByRole('button', { name: '继续优化' })).toBeInTheDocument()
})

it.each([['function', 'requirement_analysis'], ['requirement_analysis', 'extracting_text']] as const)('retains answers and submits readable instructions for %s', async (kind, name) => {
  setup({}, { ...stage, stage: name }, kind)
  const material = { ...JSON.parse(readableMaterial), questions: [{ id: 'Q1', question: '何时生效？', status: 'open' }] }
  vi.mocked(generationCandidatesApi.detail).mockResolvedValue({ ...candidate, content: JSON.stringify(material), format: 'json' })
  vi.mocked(generationCandidatesApi.revise).mockResolvedValue({ attemptId: 'next', requestId: 'req', replayed: false })
  fireEvent.click(await screen.findByRole('button', { name: /候选 candidat/ }))
  fireEvent.click(await screen.findByRole('button', { name: '继续优化' }))
  fireEvent.change(screen.getByLabelText('补充答复'), { target: { value: '立即生效' } })
  fireEvent.click(screen.getByRole('button', { name: '取消优化' }))
  fireEvent.click(screen.getByRole('button', { name: '继续优化' }))
  expect(screen.getByLabelText('补充答复')).toHaveValue('立即生效')
  fireEvent.click(screen.getByRole('button', { name: '提交优化' }))
  await waitFor(() => expect(generationCandidatesApi.revise).toHaveBeenCalledWith(
    'req', kind, name, 'candidate-b',
    expect.objectContaining({ instruction: expect.stringContaining('何时生效？\n答复：立即生效') }),
  ))
})

it('uses free-form instructions when revising requirement review', async () => {
  const reviewStage: GenerationChainStage = { ...stage, stage: 'requirement_review', label: '需求评审' }
  vi.mocked(generationCandidatesApi.current).mockResolvedValue(current)
  vi.mocked(generationCandidatesApi.list).mockResolvedValue({ items: [candidate], total: 1, page: 1, pageSize: 20 })
  vi.mocked(generationCandidatesApi.detail).mockResolvedValue({ ...candidate, content: JSON.stringify({ questions: [{ id: 'Q1', question: '待补充？' }] }), format: 'json' })
  vi.mocked(generationCandidatesApi.revise).mockResolvedValue({ attemptId: 'next', requestId: 'req', replayed: false })
  const client = createClient()
  render(<MemoryRouter><QueryClientProvider client={client}><CandidateStageWorkspace requirementId="req" projectId="project" kind="requirement_analysis" stage={reviewStage} open inspectorContainer={workspaceInspector} inspectorActionContainer={workspaceInspector} onClose={() => {}} /></QueryClientProvider></MemoryRouter>)
  fireEvent.click(await screen.findByRole('button', { name: /候选 candidat/ }))
  fireEvent.click(await screen.findByRole('button', { name: '继续优化' }))
  expect(screen.queryByLabelText('补充答复')).not.toBeInTheDocument()
  fireEvent.change(screen.getByLabelText('优化指令'), { target: { value: '补充返回规则' } })
  fireEvent.click(screen.getByRole('button', { name: '提交优化' }))
  await waitFor(() => expect(generationCandidatesApi.revise).toHaveBeenCalledWith(
    'req', 'requirement_analysis', 'requirement_review', 'candidate-b',
    expect.objectContaining({ instruction: '补充返回规则' }),
  ))
})

it('keeps an unfinished revision when navigation is canceled', async () => {
  setup()
  fireEvent.click(await screen.findByRole('button', { name: /候选 candidat/ }))
  fireEvent.click(await screen.findByRole('button', { name: '继续优化' }))
  fireEvent.change(screen.getByRole('textbox', { name: '优化指令' }), { target: { value: '未提交的要求' } })
  const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
  expect(canNavigateAway()).toBe(false)
  expect(confirm).toHaveBeenCalledOnce()
  expect(screen.getByDisplayValue('未提交的要求')).toBeInTheDocument()
})

it('reports adoption separately when starting the next stage fails', async () => {
  const pointStage: GenerationChainStage = { ...stage, stage: 'case_names', label: '测试点', continuationStage: 'detailed_cases', upstreamStages: ['requirement_analysis'] }
  vi.mocked(generationCandidatesApi.current).mockResolvedValue({ ...current, stage: 'case_names' })
  vi.mocked(generationCandidatesApi.list).mockResolvedValue({ items: [candidate], total: 1, page: 1, pageSize: 20 })
  vi.mocked(generationCandidatesApi.detail).mockResolvedValue({ ...candidate, content: 'candidate body', format: 'text' })
  vi.mocked(generationCandidatesApi.checkAdoption).mockResolvedValue({ canAdopt: true, lineageHash: 'lineage', blockingSources: [] })
  vi.mocked(generationCandidatesApi.adopt).mockResolvedValue({ requestId: 'r', candidateId: 'candidate-b', contentToken: 'new', replayed: false, continuationError: '上游已变化，请刷新后重试' })
  const client = createClient()
  render(<MemoryRouter><QueryClientProvider client={client}><CandidateStageWorkspace requirementId="req" projectId="project" kind="function" stage={pointStage} open inspectorContainer={workspaceInspector} inspectorActionContainer={workspaceInspector} onClose={() => {}} /></QueryClientProvider></MemoryRouter>)
  fireEvent.click(await screen.findByRole('button', { name: /候选 candidat/ }))
  fireEvent.click(await screen.findByRole('button', { name: '更多操作' }))
  fireEvent.click(await screen.findByRole('menuitem', { name: '采用并生成下一阶段' }))
  const confirm = await screen.findByRole('button', { name: '采用并开始生成' })
  expect(generationCandidatesApi.adopt).not.toHaveBeenCalled()
  fireEvent.change(screen.getByLabelText('生成要求（选填）'), { target: { value: '补充场景' } })
  await waitFor(() => expect(confirm).toBeEnabled())
  fireEvent.click(confirm)
  await waitFor(() => expect(notify.warning).toHaveBeenCalledWith({ title: '已采用该候选，下一阶段未启动', description: '上游已变化，请刷新后重试' }))
  expect(generationCandidatesApi.adopt).toHaveBeenCalledWith('req', 'function', 'case_names', expect.objectContaining({
    continueAfter: true, connectionId: 'llm', instruction: '补充场景', expectedCurrentToken: 'current-token',
  }))
})

it.each([
  ['interface_extract', '接口配置提取'],
  ['api_design', '接口用例设计'],
])('adopts API stage %s before starting the next stage', async (stageName, label) => {
  const apiStage: GenerationChainStage = { ...stage, stage: stageName, label, continuationStage: stageName === 'api_design' ? 'generate' : 'api_design', upstreamStages: [] }
  vi.mocked(generationCandidatesApi.current).mockResolvedValue({ ...current, stage: stageName })
  vi.mocked(generationCandidatesApi.list).mockResolvedValue({ items: [candidate], total: 1, page: 1, pageSize: 20 })
  vi.mocked(generationCandidatesApi.detail).mockResolvedValue({ ...candidate, content: 'candidate body', format: 'text' })
  vi.mocked(generationCandidatesApi.checkAdoption).mockResolvedValue({ canAdopt: true, lineageHash: 'lineage', blockingSources: [] })
  vi.mocked(generationCandidatesApi.adopt).mockResolvedValue({ requestId: 'r', candidateId: 'candidate-b', contentToken: 'new', replayed: false, continuationAttemptId: 'next' })
  const client = createClient()
  render(<MemoryRouter><QueryClientProvider client={client}><CandidateStageWorkspace requirementId="req" projectId="project" kind="api" stage={apiStage} open inspectorContainer={workspaceInspector} inspectorActionContainer={workspaceInspector} onClose={() => {}} /></QueryClientProvider></MemoryRouter>)
  fireEvent.click(await screen.findByRole('button', { name: /候选 candidat/ }))
  fireEvent.click(await screen.findByRole('button', { name: '更多操作' }))
  fireEvent.click(await screen.findByRole('menuitem', { name: '采用并生成下一阶段' }))
  const confirm = await screen.findByRole('button', { name: '采用并开始生成' })
  expect(generationCandidatesApi.adopt).not.toHaveBeenCalled()
  fireEvent.change(screen.getByLabelText('生成要求（选填）'), { target: { value: '覆盖边界' } })
  await waitFor(() => expect(confirm).toBeEnabled())
  fireEvent.click(confirm)
  await waitFor(() => expect(generationCandidatesApi.adopt).toHaveBeenCalledWith(
    'req', 'api', stageName, expect.objectContaining({
      candidateId: 'candidate-b', expectedCurrentToken: 'current-token', expectedAttemptId: 'attempt-b',
      continueAfter: true, connectionId: 'llm', instruction: '覆盖边界',
    }),
  ))
  expect(generationCandidatesApi.checkAdoption).toHaveBeenCalledOnce()
})

it('keeps unsaved candidate edits when navigation is canceled', async () => {
  setup()
  fireEvent.click(await screen.findByRole('button', { name: /候选 candidat/ }))
  fireEvent.click(await screen.findByRole('button', { name: '编辑' }))
  fireEvent.change(screen.getByLabelText('候选内容'), { target: { value: 'unsaved change' } })
  const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
  expect(canNavigateAway()).toBe(false)
  expect(confirm).toHaveBeenCalledOnce()
  expect(screen.getByDisplayValue('unsaved change')).toBeInTheDocument()
  await waitFor(() => expect(screen.getByRole('button', { name: '保存候选' })).toBeEnabled())
})

it('edits and saves candidate material through the visual view', async () => {
  setup()
  vi.mocked(generationCandidatesApi.detail).mockResolvedValue({ ...candidate, content: readableMaterial, format: 'json' })
  vi.mocked(generationCandidatesApi.edit).mockResolvedValue({} as never)
  fireEvent.click(await screen.findByRole('button', { name: /候选 candidat/ }))
  fireEvent.click(await screen.findByRole('button', { name: '编辑' }))
  const field = await screen.findByRole('textbox', { name: '保存 功能使用与业务规则 内容 1' })
  fireEvent.change(field, { target: { value: '更新后的规则' } })
  const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
  expect(canNavigateAway()).toBe(false)
  expect(confirm).toHaveBeenCalledOnce()
  fireEvent.click(screen.getByRole('button', { name: '保存候选' }))
  await waitFor(() => expect(generationCandidatesApi.edit).toHaveBeenCalledWith(
    'req', 'requirement_analysis', 'extracting_text', 'candidate-b',
    expect.objectContaining({ content: expect.stringContaining('更新后的规则') }),
  ))
})

it('edits a generated test case through the candidate visual form', async () => {
  vi.stubGlobal('DOMMatrixReadOnly', class { m22 = 1 })
  vi.stubGlobal('ResizeObserver', class {
    callback: ResizeObserverCallback
    constructor(callback: ResizeObserverCallback) { this.callback = callback }
    observe(target: Element) { queueMicrotask(() => this.callback([{ target, contentRect: { width: 400, height: 100 } } as ResizeObserverEntry], this as unknown as ResizeObserver)) }
    unobserve() {}
    disconnect() {}
  })
  vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockReturnValue(400)
  vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockReturnValue(100)
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue({ x: 0, y: 0, width: 1200, height: 800, top: 0, right: 1200, bottom: 800, left: 0, toJSON: () => ({}) } as DOMRect)
  const caseStage: GenerationChainStage = { ...stage, stage: 'detailed_cases', label: '完整用例' }
  const body = JSON.stringify({ cases: [{ case_id: 'case-1', case_module: '模块', case_title: '原名称' }] })
  vi.mocked(generationCandidatesApi.current).mockResolvedValue(current)
  vi.mocked(generationCandidatesApi.list).mockResolvedValue({ items: [candidate], total: 1, page: 1, pageSize: 20 })
  vi.mocked(generationCandidatesApi.detail).mockResolvedValue({ ...candidate, content: body, format: 'json' })
  vi.mocked(generationCandidatesApi.edit).mockResolvedValue({} as never)
  const client = createClient()
  render(<MemoryRouter><QueryClientProvider client={client}><CandidateStageWorkspace requirementId="req" projectId="project" kind="function" stage={caseStage} open inspectorContainer={workspaceInspector} inspectorActionContainer={workspaceInspector} onClose={() => {}} /></QueryClientProvider></MemoryRouter>)
  fireEvent.click(await screen.findByRole('button', { name: /候选 candidat/ }))
  fireEvent.click(await screen.findByRole('button', { name: '编辑' }))
  fireEvent.change(await screen.findByRole('textbox', { name: '用例名称' }), { target: { value: '新名称' } })
  fireEvent.click(screen.getByRole('button', { name: '保存候选' }))
  await waitFor(() => expect(generationCandidatesApi.edit).toHaveBeenCalledWith(
    'req', 'function', 'detailed_cases', 'candidate-b',
    expect.objectContaining({ content: expect.stringContaining('新名称') }),
  ))
})

it('deletes a generated case while editing the candidate', async () => {
  vi.stubGlobal('DOMMatrixReadOnly', class { m22 = 1 })
  vi.stubGlobal('ResizeObserver', class {
    callback: ResizeObserverCallback
    constructor(callback: ResizeObserverCallback) { this.callback = callback }
    observe(target: Element) { queueMicrotask(() => this.callback([{ target, contentRect: { width: 400, height: 100 } } as ResizeObserverEntry], this as unknown as ResizeObserver)) }
    unobserve() {}
    disconnect() {}
  })
  vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockReturnValue(400)
  vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockReturnValue(100)
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue({ x: 0, y: 0, width: 1200, height: 800, top: 0, right: 1200, bottom: 800, left: 0, toJSON: () => ({}) } as DOMRect)
  const caseStage: GenerationChainStage = { ...stage, stage: 'detailed_cases', label: '完整用例' }
  const body = JSON.stringify({ cases: [
    { case_id: 'case-1', case_module: '模块', case_title: '保留' },
    { case_id: 'case-2', case_module: '模块', case_title: '删除' },
  ] })
  vi.mocked(generationCandidatesApi.current).mockResolvedValue(current)
  vi.mocked(generationCandidatesApi.list).mockResolvedValue({ items: [candidate], total: 1, page: 1, pageSize: 20 })
  vi.mocked(generationCandidatesApi.detail).mockResolvedValue({ ...candidate, content: body, format: 'json' })
  vi.mocked(generationCandidatesApi.edit).mockResolvedValue({} as never)
  const client = createClient()
  render(<MemoryRouter><QueryClientProvider client={client}><CandidateStageWorkspace requirementId="req" projectId="project" kind="function" stage={caseStage} open inspectorContainer={workspaceInspector} inspectorActionContainer={workspaceInspector} onClose={() => {}} /></QueryClientProvider></MemoryRouter>)
  fireEvent.click(await screen.findByRole('button', { name: /候选 candidat/ }))
  fireEvent.click(await screen.findByRole('button', { name: '编辑' }))
  fireEvent.click(await screen.findByRole('button', { name: '删除用例：删除' }))
  fireEvent.click(await screen.findByRole('button', { name: '确认删除' }))
  fireEvent.click(screen.getByRole('button', { name: '保存候选' }))
  await waitFor(() => expect(generationCandidatesApi.edit).toHaveBeenCalledWith(
    'req', 'function', 'detailed_cases', 'candidate-b',
    expect.objectContaining({ content: expect.not.stringContaining('删除') }),
  ))
})

it('formats compact JSON without treating formatting as an unsaved edit', async () => {
  setup()
  vi.mocked(generationCandidatesApi.detail).mockResolvedValue({ ...candidate, content: '{"questions":[]}', format: 'json' })
  const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
  fireEvent.click(await screen.findByRole('button', { name: /候选 candidat/ }))
  fireEvent.click(await screen.findByRole('radio', { name: 'JSON' }))
  expect(screen.getByLabelText('候选内容')).toHaveValue('{\n  "questions": []\n}')
  fireEvent.click(screen.getByRole('button', { name: '编辑' }))
  expect(canNavigateAway()).toBe(true)
  expect(confirm).not.toHaveBeenCalled()
  fireEvent.change(screen.getByLabelText('候选内容'), { target: { value: '{"questions":[1]}' } })
  expect(canNavigateAway()).toBe(false)
})

it('passes an explicitly selected candidate as the trial upstream', async () => {
  const sourceStage: GenerationChainStage = { ...stage, stage: 'case_names', label: '测试点', upstreamStages: ['requirement_analysis'] }
  vi.mocked(generationCandidatesApi.current).mockResolvedValue(current)
  vi.mocked(generationCandidatesApi.list).mockResolvedValue({ items: [candidate], total: 1, page: 1, pageSize: 20 })
  vi.mocked(generationCandidatesApi.run).mockResolvedValue({ requestId: 'request', attemptId: 'attempt', replayed: false })
  const client = createClient()
  render(<MemoryRouter><QueryClientProvider client={client}><CandidateStageWorkspace requirementId="req" projectId="project" kind="function" stage={sourceStage} open inspectorContainer={workspaceInspector} inspectorActionContainer={workspaceInspector} onClose={() => {}} /></QueryClientProvider></MemoryRouter>)
  const generateButton = await screen.findByRole('button', { name: '生成新版本' })
  await waitFor(() => expect(generateButton).toBeEnabled())
  fireEvent.click(generateButton)
  const dialog = await findGenerateDialog()
  const select = await within(dialog).findByRole('combobox', { name: '选择 测试范围风险分析 来源' })
  await waitFor(() => expect(select.closest('.ant-select')).toHaveTextContent('当前采用内容'))
  fireEvent.mouseDown(select)
  fireEvent.click(await screen.findByText(/候选 candidat.*11\/20/, { selector: '.ant-select-item-option-content' }))
  const confirm = within(dialog).getByRole('button', { name: '开始生成' })
  await waitFor(() => expect(confirm).toBeEnabled())
  fireEvent.click(confirm)
  await waitFor(() => expect(generationCandidatesApi.run).toHaveBeenCalledWith('req', 'function', 'case_names', expect.objectContaining({
    connectionId: 'llm', generationMode: 'trial', sourceSelections: [expect.objectContaining({ sourceKind: 'candidate', candidateId: 'candidate-b', snapshotId: 'snapshot-b', expectedCandidateToken: 'token-b' })],
  })))
})

it('defaults to the current upstream without a separate source mode choice', async () => {
  const sourceStage: GenerationChainStage = { ...stage, stage: 'case_names', label: '测试点', upstreamStages: ['requirement_analysis'] }
  vi.mocked(generationCandidatesApi.current).mockResolvedValue(current)
  vi.mocked(generationCandidatesApi.list).mockResolvedValue({ items: [candidate], total: 1, page: 1, pageSize: 20 })
  vi.mocked(generationCandidatesApi.run).mockResolvedValue({ requestId: 'request', attemptId: 'attempt', replayed: false })
  const client = createClient()
  render(<MemoryRouter><QueryClientProvider client={client}><CandidateStageWorkspace requirementId="req" projectId="project" kind="function" stage={sourceStage} open inspectorContainer={workspaceInspector} inspectorActionContainer={workspaceInspector} onClose={() => {}} /></QueryClientProvider></MemoryRouter>)
  const generateButton = await screen.findByRole('button', { name: '生成新版本' })
  await waitFor(() => expect(generateButton).toBeEnabled())
  fireEvent.click(generateButton)
  const dialog = await findGenerateDialog()
  const select = await within(dialog).findByRole('combobox', { name: '选择 测试范围风险分析 来源' })
  await waitFor(() => expect(select.closest('.ant-select')).toHaveTextContent('当前采用内容'))
  expect(within(dialog).queryByRole('radio', { name: /使用当前上游|选择指定候选/ })).not.toBeInTheDocument()
  const confirm = within(dialog).getByRole('button', { name: '开始生成' })
  await waitFor(() => expect(confirm).toBeEnabled())
  fireEvent.click(confirm)
  await waitFor(() => expect(generationCandidatesApi.run).toHaveBeenCalledWith('req', 'function', 'case_names', expect.objectContaining({
    connectionId: 'llm', generationMode: 'current',
  })))
  const body = vi.mocked(generationCandidatesApi.run).mock.calls[0][3]
  expect(body).not.toHaveProperty('sourceSelections')
})

it('blocks normal generation without an adopted upstream but allows a candidate trial', async () => {
  const pointStage: GenerationChainStage = { ...stage, stage: 'case_names', label: '测试点', upstreamStages: ['requirement_analysis'] }
  vi.mocked(generationCandidatesApi.current).mockImplementation(async (_r, _k, name) => ({ ...current, stage: name, candidateId: null, invalidatedAt: null }))
  vi.mocked(generationCandidatesApi.list).mockResolvedValue({ items: [candidate], total: 1, page: 1, pageSize: 20 })
  vi.mocked(generationCandidatesApi.run).mockResolvedValue({ requestId: 'request', attemptId: 'attempt', replayed: false })
  const client = createClient()
  render(<MemoryRouter><QueryClientProvider client={client}><CandidateStageWorkspace requirementId="req" projectId="project" kind="function" stage={pointStage} open inspectorContainer={workspaceInspector} inspectorActionContainer={workspaceInspector} onClose={() => {}} /></QueryClientProvider></MemoryRouter>)
  const generateButton = await screen.findByRole('button', { name: '生成新版本' })
  await waitFor(() => expect(generateButton).toBeEnabled())
  fireEvent.click(generateButton)
  const dialog = await findGenerateDialog()
  expect(within(dialog).getByText('请先采用有效的上游内容，或选择候选进行试生成。')).toBeInTheDocument()
  const confirm = () => within(dialog).getByRole('button', { name: '开始生成' })
  expect(confirm()).toBeDisabled()
  fireEvent.mouseDown(within(dialog).getByRole('combobox', { name: '选择 测试范围风险分析 来源' }))
  fireEvent.click(await screen.findByText(/候选 candidat.*11\/20/, { selector: '.ant-select-item-option-content' }))
  await waitFor(() => expect(confirm()).toBeEnabled())
  fireEvent.click(confirm())
  await waitFor(() => expect(generationCandidatesApi.run).toHaveBeenCalledWith(
    'req', 'function', 'case_names', expect.objectContaining({ generationMode: 'trial' }),
  ))
})

it('UI 首阶段把当前画像、仓库、测试环境和个人授权作为候选输入', async () => {
  const uiStage: GenerationChainStage = { ...stage, stage: 'ui_surface', label: 'UI 元素盘点' }
  vi.mocked(generationCandidatesApi.current).mockResolvedValue({ ...current, stage: 'ui_surface' })
  vi.mocked(generationCandidatesApi.list).mockResolvedValue({ items: [], total: 0, page: 1, pageSize: 20 })
  authorization = 'gitlab'
  vi.mocked(generationCandidatesApi.run)
    .mockRejectedValueOnce(new Error('timeout'))
    .mockRejectedValueOnce(new Error('timeout'))
    .mockResolvedValue({ requestId: 'request', attemptId: 'attempt', replayed: false })
  const client = createClient()
  render(<MemoryRouter><QueryClientProvider client={client}><CandidateStageWorkspace requirementId="req" projectId="project" kind="ui" stage={uiStage} open inspectorContainer={workspaceInspector} inspectorActionContainer={workspaceInspector} onClose={() => {}} /></QueryClientProvider></MemoryRouter>)
  await waitFor(() => expect(screen.getByRole('button', { name: '生成新版本' })).toBeEnabled())
  fireEvent.click(screen.getByRole('button', { name: '生成新版本' }))
  fireEvent.click(screen.getByRole('button', { name: '确认 UI 输入' }))
  await waitFor(() => expect(generationCandidatesApi.run).toHaveBeenCalledWith('req', 'ui', 'ui_surface', expect.objectContaining({
    functionCaseIds: ['fc-1'], sourceProfileCandidateId: 'profile-a', sourceRepositoryId: 'repo-a', sourceCommitMode: 'profile', uiSurfaceBrowser: { url: 'https://test.example.test', loginNote: '账号 test，密码 fixture' }, gitlabConnectionId: 'gitlab',
  })))
  const calls = vi.mocked(generationCandidatesApi.run).mock.calls
  for (const connection of ['gitlab', 'another-gitlab']) {
    authorization = connection
    const count = calls.length
    fireEvent.click(screen.getByRole('button', { name: '确认 UI 输入' }))
    await waitFor(() => expect(calls).toHaveLength(count + 1))
  }
  expect(calls[0][3].requestId).toBeTruthy()
  expect(calls[1][3].requestId).toBe(calls[0][3].requestId)
  expect(calls[2][3].requestId).not.toBe(calls[0][3].requestId)
})

it('检查候选冻结 commit，不改变候选来源', async () => {
  const uiStage: GenerationChainStage = { ...stage, stage: 'ui_surface', label: 'UI 元素盘点' }
  vi.mocked(generationCandidatesApi.current).mockResolvedValue({ ...current, stage: 'ui_surface' })
  vi.mocked(generationCandidatesApi.list).mockResolvedValue({ items: [candidate], total: 1, page: 1, pageSize: 20 })
  vi.mocked(generationCandidatesApi.detail).mockResolvedValue({ ...candidate, content: 'candidate body', format: 'text', sourceInputs: {
    sourceKind: 'repository', repository: { repositoryId: 'repo-a', pathWithNamespace: 'team/ui', branch: 'main', commit: 'fixed', commitMode: 'profile', profileCandidateId: '', resolvedAt: '' }, cases: [], sourceBatchId: 'batch-a',
  } })
  vi.mocked(generationCandidatesApi.checkUiSource).mockResolvedValue({ pinnedCommit: 'fixed', currentCommit: 'new', branch: 'main', changed: true })
  const client = createClient()
  render(<MemoryRouter><QueryClientProvider client={client}><CandidateStageWorkspace requirementId="req" projectId="project" kind="ui" stage={uiStage} open inspectorContainer={workspaceInspector} inspectorActionContainer={workspaceInspector} onClose={() => {}} chooseGitlab={async () => 'gitlab'} /></QueryClientProvider></MemoryRouter>)
  fireEvent.click(await screen.findByRole('button', { name: /候选 candidat/ }))
  fireEvent.click(await screen.findByRole('button', { name: '检查分支更新' }))
  expect(await screen.findByText('分支已有新提交，候选仍使用冻结的 commit。')).toBeInTheDocument()
  expect(generationCandidatesApi.checkUiSource).toHaveBeenCalledWith('req', 'ui_surface', 'candidate-b', { expectedCandidateToken: 'token-b', gitlabConnectionId: 'gitlab' })
})

it('shows both sides of an import conflict before confirming the overwrite', async () => {
  const final: GenerationChainStage = { ...stage, stage: 'detailed_cases', label: '详细用例' }
  vi.mocked(generationCandidatesApi.current).mockResolvedValue({ ...current, stage: final.stage, format: 'json', content: JSON.stringify({ cases: [{ case_title: '验证登录' }] }) })
  vi.mocked(generationCandidatesApi.list).mockResolvedValue({ items: [], total: 0, page: 1, pageSize: 20 })
  vi.mocked(generationCandidatesApi.previewImport).mockResolvedValue({
    currentToken: 'current-token', fullLineageHash: 'lineage', contentHash: 'content', basisHash: 'basis',
    candidateId: 'old', targetId: '', previewToken: 'preview',
    previewExpiresAt: Math.floor(Date.now() / 1000) + 60, requiresConfirmation: true,
    conflicts: [{ normalizedName: '登录', existingCase: { title: '已有用例' }, generatedCase: { title: '新用例' } }],
  })
  const client = createClient()
  render(<MemoryRouter><QueryClientProvider client={client}><CandidateStageWorkspace requirementId="req" projectId="project" kind="function" stage={final} open inspectorContainer={workspaceInspector} inspectorActionContainer={workspaceInspector} onClose={() => {}} /></QueryClientProvider></MemoryRouter>)
  fireEvent.click(await screen.findByRole('button', { name: '预览并导入' }))
  expect(await screen.findByText('登录')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: '查看 1 个同名冲突' })).toBeInTheDocument()
  expect(screen.getByText(/已有用例/, { selector: 'pre' })).toBeInTheDocument()
  expect(screen.getByText(/新用例/, { selector: 'pre' })).toBeInTheDocument()
  expect(generationCandidatesApi.importCurrent).not.toHaveBeenCalled()
})

it('requires a formal target before previewing an API import', async () => {
  const final: GenerationChainStage = { ...stage, stage: 'generate', label: 'API 用例生成', upstreamStages: [] }
  vi.mocked(generationCandidatesApi.current).mockResolvedValue({ ...current, stage: 'generate', content: 'name: example', format: 'yaml' })
  vi.mocked(generationCandidatesApi.list).mockResolvedValue({ items: [], total: 0, page: 1, pageSize: 20 })
  vi.spyOn(api, 'getApiCollections').mockResolvedValue({ items: [{ collectionId: 'collection-a', name: '接口用例集' }] } as never)
  const client = createClient()
  render(<MemoryRouter><QueryClientProvider client={client}><CandidateStageWorkspace requirementId="req" projectId="project" kind="api" stage={final} open inspectorContainer={workspaceInspector} inspectorActionContainer={workspaceInspector} onClose={() => {}} /></QueryClientProvider></MemoryRouter>)

  fireEvent.click(await screen.findByRole('button', { name: '预览并导入' }))
  expect(await screen.findByRole('combobox', { name: '正式导入目标' })).toBeInTheDocument()
  expect(screen.getByRole('button', { name: '预览导入' })).toBeDisabled()
  expect(generationCandidatesApi.previewImport).not.toHaveBeenCalled()
})

it('does not offer import for stale adopted current content', async () => {
  const final: GenerationChainStage = { ...stage, stage: 'detailed_cases', label: '完整用例' }
  vi.mocked(generationCandidatesApi.current).mockResolvedValue({
    ...current,
    stage: 'detailed_cases',
    invalidatedAt: '2026-11-24T10:00:00Z',
    invalidatedReason: '上游内容已变化',
    content: JSON.stringify({ cases: [{ case_module: '导出', case_name: '导出成功', priority: 'P0', steps: '1. 点击导出', expected: '成功' }] }),
    format: 'json',
  })
  vi.mocked(generationCandidatesApi.list).mockResolvedValue({ items: [], total: 0, page: 1, pageSize: 20 })
  const client = createClient()
  render(<MemoryRouter><QueryClientProvider client={client}><CandidateStageWorkspace requirementId="req" projectId="project" kind="function" stage={final} open inspectorContainer={workspaceInspector} inspectorActionContainer={workspaceInspector} onClose={() => {}} /></QueryClientProvider></MemoryRouter>)

  expect(await screen.findByText(/已采用 · 待更新/)).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: '预览并导入' })).not.toBeInTheDocument()
})

it('moves the final-stage import entry into the sidebar footer and previews in a modal', async () => {
  const final: GenerationChainStage = { ...stage, stage: 'detailed_cases', label: '完整用例', upstreamStages: [] }
  vi.mocked(generationCandidatesApi.current).mockResolvedValue({
    ...current, stage: 'detailed_cases',
    content: JSON.stringify({ cases: [{ case_module: '导出', case_name: '导出成功', priority: 'P0', steps: '1. 点击导出', expected: '成功' }] }),
    format: 'json',
  })
  vi.mocked(generationCandidatesApi.list).mockResolvedValue({ items: [], total: 0, page: 1, pageSize: 20 })
  vi.mocked(generationCandidatesApi.previewImport).mockResolvedValue({
    currentToken: 'current-token', fullLineageHash: 'lineage', contentHash: 'content', basisHash: 'basis',
    candidateId: 'old', targetId: '', previewToken: 'preview',
    previewExpiresAt: Math.floor(Date.now() / 1000) + 60, requiresConfirmation: true,
    conflicts: [{ normalizedName: '登录', existingCase: { title: '已有用例' }, generatedCase: { title: '新用例' } }],
  })
  const inspector = document.createElement('div')
  inspector.dataset.testInspector = 'true'
  document.body.append(inspector)
  const client = createClient()
  render(<MemoryRouter><QueryClientProvider client={client}><CandidateStageWorkspace requirementId="req" projectId="project" kind="function" stage={final} open
    inspectorContainer={inspector} inspectorActionContainer={inspector} onClose={() => {}} /></QueryClientProvider></MemoryRouter>)

  const trigger = await within(inspector).findByRole('button', { name: '预览并导入' })
  const importRegion = within(inspector).getByRole('region', { name: '导入正式用例' })
  expect(importRegion).toBeInTheDocument()
  expect(within(importRegion).getByRole('button', { name: '生成新版本' })).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: '预览导入' })).not.toBeInTheDocument()
  expect(screen.getByText('已导入 0 / 1')).toBeVisible()
  fireEvent.click(trigger)
  expect(await screen.findByText('登录')).toBeInTheDocument()
  expect(generationCandidatesApi.previewImport).toHaveBeenCalledWith('req', 'function', 'detailed_cases',
    { expectedCurrentToken: 'current-token', selectedFunctionKeys: ['new:0'] })
})

const functionStage = { ...stage, stage: 'detailed_cases', label: '完整用例' }
const batchContent = JSON.stringify({
  cases: [{ case_title: '密码登录', case_module: '登录' }],
  historicalCaseFindings: [
    { caseId: 'C1', decision: 'modify', original: { module: '登录', title: '修改短信' } },
    { caseId: 'C2', decision: 'invalidate', original: { module: '登录', title: '移除口令' } },
    { caseId: 'C3', decision: 'reuse', original: { module: '登录', title: '登录成功' } },
  ],
})
function setupBatchImport() {
  const adopted = { ...current, stage: functionStage.stage, content: batchContent, format: 'json' }
  vi.mocked(generationCandidatesApi.current).mockResolvedValue(adopted)
  vi.mocked(generationCandidatesApi.list).mockResolvedValue({ items: [], total: 0, page: 1, pageSize: 20 })
  const client = createClient()
  render(<ConfigProvider theme={{ token: { motion: false } }}>
    <MemoryRouter><QueryClientProvider client={client}>
      <CandidateStageWorkspace requirementId="req" projectId="project" kind="function" stage={functionStage}
        open inspectorContainer={workspaceInspector} inspectorActionContainer={workspaceInspector} onClose={() => {}} />
    </QueryClientProvider></MemoryRouter>
  </ConfigProvider>)
  return { adopted, client }
}
function batchPreview() {
  return {
    currentToken: 'current-token', fullLineageHash: 'lineage', contentHash: 'content', basisHash: 'basis',
    candidateId: 'old', targetId: '', previewToken: 'preview', conflicts: [],
    previewExpiresAt: Math.floor(Date.now() / 1000) + 60, requiresConfirmation: false,
  }
}

it('功能用例分批导入默认只选新增与复用，余下历史变更手动勾选，全部导入后保留新版本', async () => {
  const { adopted } = setupBatchImport()
  const first = ['new:0', 'history:C3']
  const second = ['history:C1', 'history:C2']
  vi.mocked(generationCandidatesApi.previewImport).mockResolvedValue(batchPreview())
  vi.mocked(generationCandidatesApi.importCurrent).mockImplementation(async (_, __, ___, body) => {
    const importedFunctionKeys = body.selectedFunctionKeys?.includes('new:0') ? first : [...first, ...second]
    vi.mocked(generationCandidatesApi.current).mockResolvedValue({ ...adopted, importedFunctionKeys })
    return { imported: true, replayed: false, requiresConfirmation: false, changedCaseIds: ['new-case'], conflicts: [], importRecords: [] }
  })
  fireEvent.click(await screen.findByRole('button', { name: '预览并导入' }))
  const modal = within(await screen.findByRole('dialog', { name: '导入正式用例' }))
  const confirm = await modal.findByRole('button', { name: /确认导入 \(2\)/ })
  expect(modal.getByRole('checkbox', { name: '用例：密码登录' })).toBeChecked()
  expect(modal.getByRole('checkbox', { name: '用例：登录成功' })).toBeChecked()
  expect(modal.getByRole('checkbox', { name: '用例：修改短信' })).not.toBeChecked()
  expect(modal.getByRole('checkbox', { name: '用例：移除口令' })).not.toBeChecked()
  expect(generationCandidatesApi.previewImport).toHaveBeenCalledWith('req', 'function', 'detailed_cases',
    { expectedCurrentToken: 'current-token', selectedFunctionKeys: first })
  fireEvent.click(confirm)
  await waitFor(() => expect(screen.queryByRole('dialog', { name: '导入正式用例' })).toBeNull())
  expect(generationCandidatesApi.importCurrent).toHaveBeenCalledWith('req', 'function', 'detailed_cases',
    expect.objectContaining({ selectedFunctionKeys: first, previewToken: 'preview' }))
  expect(notify.success).toHaveBeenCalledWith(expect.objectContaining({ title: '本批导入 2 条，剩余 2 条可继续分批导入' }))
  expect(await screen.findByText('已导入 2 / 4')).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: '预览并导入' }))
  const next = within(await screen.findByRole('dialog', { name: '导入正式用例' }))
  expect(next.getByRole('checkbox', { name: '用例：登录成功' })).toBeDisabled()
  expect(next.getByRole('checkbox', { name: '用例：密码登录' })).toBeDisabled()
  expect(next.getByRole('button', { name: /预览导入/ })).toBeDisabled()
  expect(generationCandidatesApi.previewImport).toHaveBeenCalledTimes(1)
  fireEvent.click(next.getByRole('checkbox', { name: '模块：登录' }))
  fireEvent.click(next.getByRole('button', { name: /预览导入/ }))
  fireEvent.click(await next.findByRole('button', { name: /确认导入 \(2\)/ }))
  expect(await screen.findByText('该版本全部用例已导入')).toBeVisible()
  expect(generationCandidatesApi.importCurrent).toHaveBeenLastCalledWith('req', 'function', 'detailed_cases',
    expect.objectContaining({ selectedFunctionKeys: second }))
  expect(screen.getByText('已全部导入 4')).toBeVisible()
  expect(screen.queryByRole('button', { name: '预览并导入' })).toBeNull()
  expect(screen.getByRole('button', { name: '生成新版本' })).toBeVisible()
})

it('变更勾选使在途和已完成预览失效，必须重新预览才能确认导入', async () => {
  let resolvePreview!: (preview: ReturnType<typeof batchPreview>) => void
  const pending = new Promise<ReturnType<typeof batchPreview>>(resolve => { resolvePreview = resolve })
  vi.mocked(generationCandidatesApi.previewImport).mockResolvedValue(batchPreview()).mockReturnValueOnce(pending)
  setupBatchImport()
  fireEvent.click(await screen.findByRole('button', { name: '预览并导入' }))
  const modal = within(await screen.findByRole('dialog', { name: '导入正式用例' }))
  fireEvent.click(modal.getByRole('checkbox', { name: '用例：密码登录' }))
  await act(async () => { resolvePreview(batchPreview()); await pending })
  const preview = await modal.findByRole('button', { name: /预览导入/ })
  await waitFor(() => expect(preview).toBeEnabled())
  expect(modal.queryByRole('button', { name: /确认导入/ })).toBeNull()
  fireEvent.click(preview)
  expect(await modal.findByRole('button', { name: /确认导入 \(1\)/ })).toBeVisible()
  expect(generationCandidatesApi.previewImport).toHaveBeenLastCalledWith('req', 'function', 'detailed_cases',
    { expectedCurrentToken: 'current-token', selectedFunctionKeys: ['history:C3'] })
  fireEvent.click(modal.getByRole('checkbox', { name: '用例：修改短信' }))
  expect(modal.queryByRole('button', { name: /确认导入/ })).toBeNull()
  expect(modal.queryByText('预览完成，没有同名冲突')).toBeNull()
  fireEvent.click(modal.getByRole('button', { name: /预览导入/ }))
  expect(await modal.findByRole('button', { name: /确认导入 \(2\)/ })).toBeVisible()
  expect(generationCandidatesApi.previewImport).toHaveBeenLastCalledWith('req', 'function', 'detailed_cases',
    { expectedCurrentToken: 'current-token', selectedFunctionKeys: ['history:C3', 'history:C1'] })
  expect(generationCandidatesApi.importCurrent).not.toHaveBeenCalled()
})

it('当前版本的导入进度从其他会话更新时，旧选择和预览不能继续提交', async () => {
  vi.mocked(generationCandidatesApi.previewImport).mockResolvedValue(batchPreview())
  const { adopted, client } = setupBatchImport()
  fireEvent.click(await screen.findByRole('button', { name: '预览并导入' }))
  expect(await screen.findByText('确认导入 (2)')).toBeInTheDocument()
  const updated = { ...adopted, importedFunctionKeys: ['new:0'] }
  vi.mocked(generationCandidatesApi.current).mockResolvedValue(updated)
  client.setQueryData(['candidateWorkflow', 'req', 'function', 'detailed_cases', 'current'], updated)
  await waitFor(() => expect(screen.queryByText('确认导入 (2)')).toBeNull())
  fireEvent.click(screen.getByRole('button', { name: '预览并导入' }))
  expect(await screen.findByText('确认导入 (1)')).toBeInTheDocument()
  expect(generationCandidatesApi.previewImport).toHaveBeenLastCalledWith('req', 'function', 'detailed_cases',
    { expectedCurrentToken: 'current-token', selectedFunctionKeys: ['history:C3'] })
})

it('offers element-library import for adopted UI surface content', async () => {
  const surfaceStage: GenerationChainStage = { stage: 'ui_surface', label: 'UI 元素盘点', order: 10, state: 'approved', upstreamStages: [] }
  vi.mocked(generationChainApi.uiSurfaceElementImport).mockResolvedValue({
    dryRun: true,
    repository: { softwareRepositoryId: 'repo-1', name: '前台应用' },
    groups: [{ routeTemplate: '/records', name: '记录', status: 'create', total: 1, create: 1, existing: 0, skipped: 0, verified: 1, pending: 0 }],
    totals: { total: 1, create: 1, existing: 0, skipped: 0, verified: 1, pending: 0 },
    skippedItems: [],
    createdElementIds: [],
  })
  setup({
    candidateId: 'surface-1',
    content: JSON.stringify({ schemaVersion: 'ui_test_surface/1.0', app: {}, pages: [], controls: [] }),
    format: 'json',
  }, surfaceStage, 'ui')

  const trigger = await screen.findByRole('button', { name: '导入元素库' })
  expect(screen.getByRole('region', { name: '导入元素库' })).toBeInTheDocument()
  fireEvent.click(trigger)
  expect(await screen.findByText('本次可导入')).toBeInTheDocument()
  expect(generationChainApi.uiSurfaceElementImport).toHaveBeenCalledWith('req', {
    expectedCurrentToken: 'current-token',
    dryRun: true,
  })
})

it('shows cross-request coverage gaps for the adopted matched API result', async () => {
  const apiStage: GenerationChainStage = { ...stage, stage: 'generate', label: 'API 用例生成' }
  setup({ stage: apiStage.stage, candidateId: 'adopted-api', content: 'cases: []\n', format: 'yaml' }, apiStage, 'api')
  vi.mocked(generationCandidatesApi.detail).mockResolvedValue({
    ...candidate, candidateId: 'adopted-api', isCurrent: true, content: 'cases: []\n', format: 'yaml',
    apiMatchContext: {
      confirmationId: 'cf-1', scenarioIds: ['sc-1'], excludedScenarioIds: ['sc-2'],
      evidence: [], scenarios: [{ scenarioId: 'sc-1', title: '下单后取消', actions: [], dependencies: [], unresolved: [] }],
      coverageGaps: [{ code: 'cross_request_data', scenarioId: 'sc-1', detail: '创建接口返回的订单 ID 需要传给取消接口。' }],
    },
    apiMatchCaseSources: { cases: [{ caseOrderNo: 1, name: '取消订单', interfaceId: 'if-1', recordVersion: 3, actionIds: ['a1'] }],
      coverageGaps: [{ code: 'action_not_covered', interfaceKey: 'if_1', actionId: 'a2' }] },
  })
  const source = await screen.findByRole('region', { name: '接口匹配来源' })
  expect(source).toHaveTextContent('已确认场景 · 下单后取消')
  expect(source).toHaveTextContent('本次排除 1 个场景')
  expect(source).toHaveTextContent('创建接口返回的订单 ID 需要传给取消接口。')
  expect(source).toHaveTextContent('设计覆盖缺口（1）')
  expect(generationCandidatesApi.detail).toHaveBeenCalledWith('req', 'api', 'generate', 'adopted-api')
})

it.each([true, false])('保留精确提取候选，采用槽位变化时只刷新标记（初始已采用 %s）', async alreadyAdopted => {
  const extract = { ...stage, stage: 'interface_extract', label: '接口配置提取' }
  const first = { ...current, stage: extract.stage, candidateId: candidate.candidateId,
    content: JSON.stringify({ exact: { method: 'GET', path: '/exact-extraction' } }), format: 'json' }
  const other = { ...first, candidateId: 'other-adopted', currentToken: 'changed',
    content: JSON.stringify({ other: { method: 'GET', path: '/unrelated-later-extraction' } }) }
  const { client } = setup(alreadyAdopted ? first : other, extract, 'api', {
    ...candidate, isCurrent: alreadyAdopted, content: first.content, format: 'json',
  })
  const focus = () => screen.getByRole('region', { name: '当前查看' })
  fireEvent.click(await screen.findByRole('radio', { name: 'JSON' }))
  expect(await screen.findByDisplayValue(/exact-extraction/)).toBeInTheDocument()
  if (!alreadyAdopted) {
    vi.mocked(generationCandidatesApi.checkAdoption).mockResolvedValue({ canAdopt: true } as never)
    vi.mocked(generationCandidatesApi.adopt).mockImplementation(async () => {
      vi.mocked(generationCandidatesApi.current).mockResolvedValue(first)
      return { attemptId: candidate.currentAttemptId } as never
    })
    fireEvent.click(await screen.findByRole('button', { name: '采用' }))
    await waitFor(() => expect(generationCandidatesApi.adopt).toHaveBeenCalled())
  }
  await waitFor(() => expect(focus()).toHaveTextContent('当前采用'))
  expect(screen.queryByRole('button', { name: '查看当前内容' })).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: '采用' })).not.toBeInTheDocument()
  vi.mocked(generationCandidatesApi.current).mockResolvedValue(other)
  act(() => client.setQueryData(['candidateWorkflow', 'req', 'api', 'interface_extract', 'current'], other))
  await waitFor(() => expect(focus()).toHaveTextContent('候选'))
  expect(screen.queryByDisplayValue(/unrelated-later-extraction/)).not.toBeInTheDocument()
  expect(screen.getByDisplayValue(/exact-extraction/)).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: '查看当前内容' }))
  expect(await screen.findByDisplayValue(/unrelated-later-extraction/)).toBeInTheDocument()
})

it('在其他已采用候选旁可冷重开目标的授权生效回执', async () => {
  const resultStage = { ...stage, stage: 'generate', label: 'API 用例生成' }
  vi.spyOn(api, 'getApiCollections').mockResolvedValue({ items: [{
    collectionId: 'collection-1', name: '订单用例集', effectiveImportId: 'receipt-1',
  }] } as never)
  const receipt = {
    importId: 'receipt-1', targetType: 'api_collection', targetId: 'collection-1', sourceCandidateId: 'source-1',
    changedCaseIds: ['case-8'], targetCaseCount: 4,
    apiMatchCaseSources: { 'case-8': { caseOrderNo: 1, interfaceId: 'if-8', recordVersion: 2, actionIds: ['a8'] } },
  }
  const fetcher = vi.fn(async () => Response.json({ code: 0, data: receipt }))
  vi.stubGlobal('fetch', fetcher)
  setup({ stage: 'generate', candidateId: 'adopted-other', content: 'cases: []', format: 'yaml' }, resultStage, 'api')
  fireEvent.click(await screen.findByText('查看正式导入来源'))
  fireEvent.click(await screen.findByRole('button', { name: '查看 订单用例集 的生效回执' }))
  expect(await screen.findByText('source-1')).toBeInTheDocument()
  expect(await screen.findByText('case-8')).toBeInTheDocument()
  expect(fetcher).toHaveBeenCalledWith('/v1/requirements/req/generation/api/stages/generate/imports/receipt-1', expect.anything())
})

it('性能场景直接显示已采用清单和数量，不请求 API 提取结果', async () => {
  vi.spyOn(interfaceConfigApi, 'current').mockResolvedValue({
    ...current, stage: 'interface_config', candidateId: 'abcdefgh-1',
    interfaceConfig: { schemaVersion: 'api_interface_config/1.0', interfaceIds: ['a', 'b'], items: [] },
  })
  setup({ content: '', candidateId: null }, {
    ...stage, stage: 'perf_scenarios', label: '性能场景分析', upstreamStages: ['extracting_text', 'interface_config'],
  }, 'perf')
  const start = screen.getByRole('button', { name: '生成新版本' })
  await waitFor(() => expect(start).toBeEnabled())
  fireEvent.click(start)
  const dialog = await findGenerateDialog()
  expect(await within(dialog).findByText('当前采用 abcdefgh · 2 个接口')).toBeInTheDocument()
  expect(generationCandidatesApi.current).not.toHaveBeenCalledWith('req', 'api', 'interface_extract')
})

it('已有采用内容时运行中不叠加子 Agent 进度，点击生成中卡片后才展示并可切回当前采用', async () => {
  const runningStage: GenerationChainStage = {
    stage: 'detailed_cases',
    label: '完整用例',
    order: 2,
    state: 'running',
    upstreamStages: [],
    activeRunId: 'modules-run-99',
    moduleGeneration: {
      attemptId: 'modules-run-99',
      sequence: 3,
      concurrency: 2,
      status: 'merging',
      modules: [
        { id: '0', module: '作业标签管理', status: 'completed', caseCount: 34, elapsedMs: 49000, repairAttempt: 0 },
      ],
    },
  }
  setup({
    stage: 'detailed_cases',
    candidateId: '453414ef-0001',
    active: true,
    content: JSON.stringify({ cases: [{ case_module: '作业标签管理', case_name: '新建标签', priority: 'P0', steps: '1. 创建', expected: '成功' }] }),
    format: 'json',
  }, runningStage, 'function')

  expect(await screen.findByText('453414ef')).toBeInTheDocument()
  expect(screen.queryByRole('region', { name: '模块生成进度' })).not.toBeInTheDocument()

  const runningCard = await screen.findByRole('button', { name: '查看正在生成的新候选' })
  fireEvent.click(runningCard)

  const panel = await screen.findByRole('region', { name: '模块生成进度' })
  expect(within(panel).getByText('子 Agent 执行进度')).toBeVisible()
  expect(within(panel).getByText('作业标签管理')).toBeVisible()

  fireEvent.click(screen.getByRole('button', { name: '查看当前内容' }))
  await waitFor(() => expect(screen.queryByRole('region', { name: '模块生成进度' })).not.toBeInTheDocument())
  expect(await screen.findByRole('button', { name: '查看正在生成的新候选' })).toBeInTheDocument()
})

it('测试点已有采用内容时运行中同样不叠加进度，点击生成中卡片后才展示', async () => {
  const pointsStage: GenerationChainStage = {
    stage: 'case_names',
    label: '测试点',
    order: 1,
    state: 'running',
    upstreamStages: [],
    activeRunId: 'points-run-1',
    moduleGeneration: {
      attemptId: 'points-run-1',
      stage: 'case_names',
      sequence: 2,
      concurrency: 2,
      status: 'reviewing',
      reviewRound: 1,
      modules: [
        { id: '0', module: '作业标签管理', status: 'completed', caseCount: 0, pointCount: 12, elapsedMs: 18000, repairAttempt: 0 },
      ],
    },
  }
  setup({
    stage: 'case_names',
    candidateId: 'points-adopted-1',
    active: true,
    content: JSON.stringify({ groups: [{ group_name: '作业标签管理', points: [{ point_id: 'TP-1', title: '创建标签' }] }] }),
    format: 'json',
  }, pointsStage, 'function')

  expect(await screen.findByText('points-a')).toBeInTheDocument()
  expect(screen.queryByRole('region', { name: '测试点分组进度' })).not.toBeInTheDocument()

  fireEvent.click(await screen.findByRole('button', { name: '查看正在生成的新候选' }))
  const panel = await screen.findByRole('region', { name: '测试点分组进度' })
  expect(within(panel).getByText('子 Agent 执行进度')).toBeVisible()
  expect(within(panel).getByText('作业标签管理')).toBeVisible()
})

it('被下游引用时禁止处置并允许切换采用', async () => {
  setup()
  vi.mocked(generationCandidatesApi.detail).mockResolvedValue({ ...candidate, content: 'candidate body', format: 'text',
    blockingReferences: [{ chainKind: 'function', stage: 'case_names', relation: 'downstream', candidateId: '123456789', isCurrent: false }] })
  fireEvent.click(await screen.findByRole('button', { name: /候选 candidat/ }))
  expect(await screen.findByText(/下游候选 12345678/)).toBeVisible()
  expect(screen.getByRole('button', { name: '采用' })).toBeEnabled()
  fireEvent.click(screen.getByRole('button', { name: '更多操作' }))
  for (const name of ['拒绝候选', '删除候选']) {
    expect(await screen.findByRole('menuitem', { name })).toHaveAttribute('aria-disabled', 'true')
  }
})

it('上游版本变化只提示，确认生成前默认使用最新采用内容', async () => {
  setup({ upstreamDrift: [{ chainKind: 'function', stage: 'requirement_analysis', usedCandidateId: 'old-id', usedSnapshotId: 's1', currentCandidateId: 'new-id', currentSnapshotId: 's2', status: 'outdated' }] },
    { ...stage, stage: 'case_names', label: '测试点', upstreamStages: ['requirement_analysis'] }, 'function')
  expect(await screen.findByText(/已切换为新版本 new-id.*旧版 old-id/)).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: '基于最新上游生成新候选' }))
  const dialog = await findGenerateDialog()
  await waitFor(() => expect(within(dialog).getByRole('combobox', { name: '选择 测试范围风险分析 来源' }).closest('.ant-select')).toHaveTextContent('当前采用内容'))
  expect(generationCandidatesApi.run).not.toHaveBeenCalled()
  expect(generationCandidatesApi.adopt).not.toHaveBeenCalled()
})

it('从上游变更提示直接进入 UI 盘点向导', async () => {
  setup({ upstreamDrift: [{ chainKind: 'requirement_analysis', stage: 'extracting_text', usedCandidateId: 'old-id', usedSnapshotId: 's1', currentCandidateId: 'new-id', currentSnapshotId: 's2', status: 'outdated' }] },
    { ...stage, stage: 'ui_surface', label: 'UI 元素盘点', upstreamStages: ['extracting_text'] }, 'ui')
  fireEvent.click(await screen.findByRole('button', { name: '基于最新上游生成新候选' }))
  expect(screen.getByRole('button', { name: '确认 UI 输入' })).toBeVisible()
  expect(screen.queryByText('执行配置')).toBeNull()
  expect(generationCandidatesApi.run).not.toHaveBeenCalled()
})

it('性能审查预选唯一模型并保留固定审查指令', async () => {
  setup({}, { ...stage, stage: 'perf_scenarios', label: '性能场景分析' }, 'perf')
  vi.mocked(generationCandidatesApi.revise).mockResolvedValue({ attemptId: 'next', requestId: 'req', replayed: false })
  fireEvent.click(await screen.findByRole('button', { name: /候选 candidat/ }))
  fireEvent.click(await screen.findByRole('button', { name: 'AI 审查与修正' }))
  const confirm = await screen.findByRole('button', { name: '开始审查' })
  expect(screen.queryByLabelText('生成要求（选填）')).toBeNull()
  expect(confirm.closest('[role="dialog"]')).toHaveTextContent('独立审查版本 candidat')
  await waitFor(() => expect(confirm).toBeEnabled())
  fireEvent.click(confirm)
  await waitFor(() => expect(generationCandidatesApi.revise).toHaveBeenCalledWith('req', 'perf', 'perf_scenarios', 'candidate-b',
    expect.objectContaining({ connectionId: 'llm', perfReviewOnly: true, instruction: expect.stringContaining('独立审查') })))
})

it('确认期间接口配置刷新仍校验点击时的来源令牌', async () => {
  vi.mocked(generationCandidatesApi.current).mockResolvedValue(current)
  vi.mocked(generationCandidatesApi.list).mockResolvedValue({ items: [], total: 0, page: 1, pageSize: 20 })
  vi.mocked(generationCandidatesApi.run).mockResolvedValue({ requestId: 'request', attemptId: 'next', replayed: false })
  const client = createClient()
  const view = (token: string) => <MemoryRouter><QueryClientProvider client={client}>
    <CandidateStageWorkspace requirementId="req" projectId="project" kind="api" open
      stage={{ ...stage, stage: 'interface_extract', label: '接口配置提取' }}
      inspectorContainer={workspaceInspector} inspectorActionContainer={workspaceInspector} onClose={() => {}}
      runSourceGuard={{
        source: { chainKind: 'api', stage: 'interface_config', sourceKind: 'current', expectedCurrentToken: token },
        onStart: vi.fn(), onError: error => { throw error },
      }} />
  </QueryClientProvider></MemoryRouter>
  const { rerender } = render(view('token-a'))
  const start = await screen.findByRole('button', { name: '生成新版本' })
  await waitFor(() => expect(start).toBeEnabled())
  fireEvent.click(start)
  const confirm = await screen.findByRole('button', { name: '开始生成' })
  rerender(view('token-b'))
  await waitFor(() => expect(confirm).toBeEnabled())
  fireEvent.click(confirm)
  await waitFor(() => expect(generationCandidatesApi.run).toHaveBeenCalledWith('req', 'api', 'interface_extract',
    expect.objectContaining({ requiredCurrentSource: expect.objectContaining({ expectedCurrentToken: 'token-a' }) })))
})

it('录制完整但当前环境断言失败的候选可采用并预览导入', async () => {
  const uiRecordedCases: CurrentStage['uiRecordedCases'] = {
    schemaVersion: 'ui_recorded_cases/1.0', environmentId: 'env', environmentName: '测试', baseUrl: 'https://qa.test',
    sourceRepository: null, writeMode: 'read_only', cases: [{
      functionCaseId: 'f1', functionCaseTitle: '表单登录', name: '登录', module: '认证', status: 'suspected_defect',
      coverage: 'full', limitations: [], blockingCategory: null, blockingReason: null, repairRounds: 0,
      stepsJson: [{ orderNo: 1, keyword: 'assert_text', stepName: '检查欢迎语', operationValue: '欢迎' }],
      stepMapping: [], replay: null, metrics: { exploreDurationMs: 1, replayDurationMs: 0, llmCalls: 1, cacheHits: 0, sourceFilesRead: 0 },
    }],
  }
  const output = { stage: 'ui_yaml', format: 'yaml', content: '- name: 登录', uiRecordedCases } as const
  vi.spyOn(api, 'getProjectUiTestSuites').mockResolvedValue(Object.assign([], { items: [], total: 0 }))
  setup({ stage: 'ui_yaml', candidateId: null, content: null }, { ...stage, stage: 'ui_yaml', label: '用例 YAML' }, 'ui')
  vi.mocked(generationCandidatesApi.detail).mockResolvedValue({ ...candidate, ...output })
  vi.mocked(generationCandidatesApi.checkAdoption).mockResolvedValue({ canAdopt: true, lineageHash: 'lineage', blockingSources: [] })
  vi.mocked(generationCandidatesApi.adopt).mockResolvedValue({ requestId: 'request', candidateId: candidate.candidateId, contentToken: 'token-new', replayed: false })
  fireEvent.click(await screen.findByRole('button', { name: /候选 candidat/ }))
  expect(await screen.findByText(/1 条用例可在采用后导入/)).toBeVisible()
  vi.mocked(generationCandidatesApi.current).mockResolvedValue({ ...current, ...output, candidateId: candidate.candidateId })
  fireEvent.click(screen.getByRole('button', { name: '采用' }))
  expect(await screen.findByRole('button', { name: '预览并导入' })).toBeEnabled()
  expect(generationCandidatesApi.adopt).toHaveBeenCalledOnce()
})

it.each([false, true])('UI YAML 直接预览项目用例库的覆盖绑定与同名冲突，无需测试集（录制模式 %s）', async recorded => {
  const uiRecordedCases: CurrentStage['uiRecordedCases'] = recorded ? {
    schemaVersion: 'ui_recorded_cases/1.0', environmentId: 'env', environmentName: '测试', baseUrl: 'https://qa.test',
    sourceRepository: null, writeMode: 'read_only', cases: [{
      functionCaseId: 'f1', functionCaseTitle: '表单登录', name: '登录', module: '认证', status: 'partial',
      coverage: 'partial', limitations: ['不含验证码'], blockingCategory: null, blockingReason: null, repairRounds: 0,
      stepsJson: [], stepMapping: [], metrics: { exploreDurationMs: 1, replayDurationMs: 1, llmCalls: 1, cacheHits: 0, sourceFilesRead: 0 },
      replay: { runId: 'run', status: 'success', durationMs: 1, failedStepOrder: null, errorMessage: '', tracePath: '', stepResults: [] },
    }],
  } : null
  vi.spyOn(api, 'getProjectUiTestSuites').mockResolvedValue(Object.assign([], { items: [], total: 0 }))
  vi.mocked(generationCandidatesApi.previewImport).mockResolvedValue({
    currentToken: 'current-token', fullLineageHash: 'lineage', contentHash: 'content', basisHash: 'basis',
    candidateId: 'old', targetId: 'project', previewToken: 'preview', conflicts: [{ normalizedName: '登录' }],
    previewExpiresAt: Math.floor(Date.now() / 1000) + 60, requiresConfirmation: true,
    uiImportItems: [{ name: '登录', module: '认证', stepCount: 1, softwareRepositoryId: recorded ? null : 'repo', conflictCaseId: 'old-case',
      bindings: [{ functionCaseId: 'f1', functionCaseTitle: '表单登录', coverage: 'partial', limitations: '不含验证码' }] }],
  })
  vi.mocked(generationCandidatesApi.importCurrent).mockResolvedValue({
    imported: true, replayed: false, requiresConfirmation: false, changedCaseIds: ['old-case'], conflicts: [], importRecords: [],
  })
  setup({ stage: 'ui_yaml', format: 'yaml', content: '- name: 登录', uiRecordedCases }, { ...stage, stage: 'ui_yaml', label: '用例 YAML' }, 'ui')
  if (recorded) {
    expect(await screen.findByText('部分覆盖 1')).toBeInTheDocument()
    fireEvent.click(screen.getByText('查看 YAML'))
    expect(await screen.findByDisplayValue('- name: 登录')).toBeInTheDocument()
  }
  fireEvent.click(await screen.findByRole('button', { name: '预览并导入' }))
  await waitFor(() => expect(screen.getByText(/表单登录.*部分覆盖.*不含验证码/)).toBeInTheDocument())
  expect(screen.getByText(/当前项目 · UI 用例库/)).toBeInTheDocument()
  expect(vi.mocked(generationCandidatesApi.previewImport).mock.calls[0][3]).not.toHaveProperty('targetId')
  fireEvent.click(screen.getByText('确认覆盖并导入'))
  await waitFor(() => expect(generationCandidatesApi.importCurrent).toHaveBeenCalledWith('req', 'ui', 'ui_yaml', expect.objectContaining({ confirmOverwrite: true })))
})

it('UI YAML 没有上游候选时也能打开录制配置', async () => {
  vi.spyOn(api, 'getProjectUiTestSuites').mockResolvedValue([] as never)
  vi.spyOn(api, 'getApiEnvironments').mockResolvedValue([] as never)
  vi.spyOn(api, 'getProjectFunctionTestCases').mockResolvedValue([] as never)
  setup({ candidateId: null, content: null, stage: 'ui_yaml' },
    { ...stage, state: 'not_started', stage: 'ui_yaml', upstreamStages: ['ui_surface', 'ui_design'] }, 'ui')
  fireEvent.click(await screen.findByRole('button', { name: '录制式单用例生成（试点）' }))
  expect(await screen.findByRole('button', { name: '开始录制' })).toBeDisabled()
  expect(await screen.findByText(/当前需求没有有效的正式功能用例/)).toBeInTheDocument()
})
