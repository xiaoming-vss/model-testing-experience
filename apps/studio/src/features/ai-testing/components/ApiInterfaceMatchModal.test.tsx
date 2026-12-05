import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { TestThemeProvider } from '@/test/TestThemeProvider'
import { interfaceLibraryApi } from '@/features/interface-library/api/interfaceLibrary.api'
import { createInterface, longMatchRun, longPrecondition, matchBase, matchRun, selectCreate } from './apiInterfaceMatch.fixture'
import type { MatchDraft, MatchRun } from '../api/apiInterfaceMatch.api'
import { ApiInterfaceMatchModal } from './ApiInterfaceMatchModal'

const access = vi.hoisted(() => ({ can: vi.fn(() => true) }))
vi.mock('@/domain/projects/hooks/useProjectAccess', () => ({ useProjectAccess: () => access }))
vi.mock('../hooks/usePersonalLlmChoice', () => ({
  usePersonalLlmChoice: () => ({ choose: async () => 'personal-llm', dialog: null }),
}))

let snapshot: MatchRun | null
const fetcher = vi.fn<typeof fetch>()
const clients: QueryClient[] = []
const json = (data: unknown, status = 200) => Response.json(
  { code: status === 200 ? 0 : status, message: status === 200 ? 'OK' : '接口匹配操作未完成', data },
  { status },
)
const scopeButton = () => screen.getByRole('button', { name: '确认并提取配置' })
const refreshGet = () => json({ run: snapshot })
const draftResponse = ({ draftRevision, selections, repositoryReviews, invalidations, eligibleScenarioIds }: MatchDraft) =>
  json({ draftRevision, selections, repositoryReviews, invalidations, eligibleScenarioIds })
const body = (index: number) => JSON.parse(String(fetcher.mock.calls[index][1]?.body))
const methods = () => fetcher.mock.calls.map(([, init]) => init?.method ?? 'GET')
const extractionReply = (attemptId: string, extra: Record<string, unknown> = {}) => {
  fetcher.mockImplementationOnce(async (_url, init) => {
    const submitted = JSON.parse(String(init?.body))
    return json({ confirmationId: 'confirmation-1', extractionAttemptId: attemptId, matchCurrentToken: 'match-token',
      requirementId: 'req', requestId: submitted.requestId, candidateId: 'candidate-1', runId: 'run-1',
      status: 'extract_queued', replayed: true, ...extra })
  })
}

const coverageTable = () => within(screen.getByRole('table', { name: '场景覆盖清单' }))
const coverageFilter = (name: string) => within(screen.getByRole('group', { name: '按覆盖状态筛选' }))
  .getByRole('button', { name })
const filterCoverage = (name: string) => userEvent.click(coverageFilter(name))
function deferDraftReply(reply: () => Response) {
  let release!: () => void
  const saving = new Promise<void>(resolve => { release = resolve })
  fetcher.mockImplementationOnce(async () => {
    await saving
    return reply()
  })
  return release
}

async function moveDraftFocus(user: ReturnType<typeof userEvent.setup>, destination: string) {
  const repositoryButton = within(screen.getByRole('region', { name: '软件仓库检索范围' })).getByRole('button')
  repositoryButton.focus()
  if (destination === '仓库按钮') return repositoryButton
  for (const name of ['全部', '待补齐', '待复核', '可生成']) {
    await user.tab()
    expect(coverageFilter(name)).toHaveFocus()
  }
  await user.tab()
  const scenarioToggle = screen.getByRole('button', { name: '创建待支付订单 · 收起' })
  expect(scenarioToggle).toHaveFocus()
  return scenarioToggle
}

async function openScenario(name = '创建待支付订单') {
  const title = await screen.findByRole('rowheader', { name })
  const toggle = within(title.closest('tr')!).getByRole('button')
  if (toggle.getAttribute('aria-expanded') === 'false') await userEvent.click(toggle)
  return toggle
}

async function showCreate() {
  await openScenario()
  return screen.findByText('预选')
}

function mount(overrides: Partial<Parameters<typeof ApiInterfaceMatchModal>[0]> = {},
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } })) {
  if (!clients.includes(client)) clients.push(client)
  const props = {
    actorId: 'actor-1', projectId: 'project', requirementId: 'req', canWrite: true, busy: false,
    onOpenExtraction: vi.fn(), onClose: vi.fn(), onManual: vi.fn(), ...overrides,
  }
  const result = render(<TestThemeProvider><QueryClientProvider client={client}>
    <ApiInterfaceMatchModal {...props} />
  </QueryClientProvider></TestThemeProvider>)
  return { ...result, props, client }
}

beforeEach(() => {
  snapshot = matchRun()
  access.can.mockReturnValue(true)
  fetcher.mockReset().mockImplementation(async (url, init) => {
    if (url === `${matchBase}/runs/latest` && !init?.method) return refreshGet()
    throw new Error(`Unexpected request ${init?.method ?? 'GET'} ${url}`)
  })
  vi.stubGlobal('fetch', fetcher)
})
afterEach(() => {
  cleanup()
  clients.splice(0).forEach(client => client.clear())
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

it('启动独立运行，重新打开后轮询到匹配候选', async () => {
  snapshot = null
  const { unmount } = mount()
  const user = userEvent.setup()
  await screen.findByRole('button', { name: '开始匹配' })
  fetcher.mockImplementationOnce(async () => refreshGet()).mockImplementationOnce(async (url, init) => {
    expect(url).toBe(`${matchBase}/runs`)
    expect(init?.method).toBe('POST')
    snapshot = { runId: 'run-1', attemptId: 'run-1', previousRunId: null, status: 'queued', freshness: 'current', repositories: [], invalidations: [] }
    return json({ runId: 'run-1', attemptId: 'run-1', status: 'queued', replayed: false })
  })
  await user.click(screen.getByRole('button', { name: '开始匹配' }))
  await screen.findByText('等待匹配')
  expect(body(2)).toEqual({ requestId: expect.stringMatching(/^[\da-f-]{36}$/), connectionId: 'personal-llm' })
  unmount()
  mount()
  await screen.findByText('等待匹配')
  snapshot = longMatchRun()
  expect(await screen.findByText('匹配完成，待确认', {}, { timeout: 3500 })).toBeVisible()
  expect(coverageTable().getAllByRole('rowheader')).toHaveLength(8)
  expect(coverageTable().queryByRole('button', { expanded: true })).not.toBeInTheDocument()
})

it('长场景默认折叠，只显示主动展开的动作候选，筛选仅保留可见的展开行', async () => {
  const run = longMatchRun()
  snapshot = run
  mount()
  const title = run.scenarios[0].title
  await screen.findByRole('rowheader', { name: title })
  expect(coverageTable().getAllByRole('rowheader')).toHaveLength(8)
  expect(coverageTable().queryByRole('button', { expanded: true })).not.toBeInTheDocument()
  const toggle = await openScenario(title)
  const detail = screen.getByRole('region', { name: `${title}详情` })
  const actions = within(detail).getAllByRole('region')
  expect(actions).toHaveLength(4)
  expect(within(actions[0]).getByText(/已选 更新任务/)).toBeVisible()
  expect(within(actions[1]).getByText(/前置 · 任务已创建/)).not.toBeVisible()
  expect(within(actions[1]).getByRole('button', { name: '查看接口定义' })).not.toBeVisible()
  await userEvent.click(within(actions[1]).getByText('接口候选（1）'))
  expect(within(actions[1]).getByRole('button', { name: '查看接口定义' })).toBeVisible()
  expect(within(actions[2]).getByRole('button', { name: '查看接口定义' })).not.toBeVisible()
  await userEvent.click(within(actions[1]).getByText('匹配依据与字段差异'))
  expect(within(actions[1]).getByText(longPrecondition)).toBeVisible()
  await userEvent.click(within(actions[1]).getByText('动作条件'))
  expect(within(actions[1]).getByText(/前置 · 任务已创建/)).toBeVisible()
  await filterCoverage('待补齐')
  expect(toggle).toHaveAttribute('aria-expanded', 'true')
  await filterCoverage('待复核')
  expect(coverageTable().getAllByRole('rowheader')).toHaveLength(1)
  expect(coverageTable().queryByRole('button', { expanded: true })).not.toBeInTheDocument()
  await filterCoverage('全部')
  expect(coverageTable().getAllByRole('rowheader')).toHaveLength(8)
  expect(coverageTable().queryByRole('button', { expanded: true })).not.toBeInTheDocument()
})

it('显示证据，取消预选并从服务端恢复草稿，然后显式确认独立场景', async () => {
  const { props } = mount()
  const user = userEvent.setup()
  await showCreate()
  await user.click(screen.getByText('接口候选（1）'))
  await user.click(screen.getByText('匹配依据与字段差异'))
  const action = screen.getByRole('region', { name: '1. 创建订单' })
  expect(within(action).getByText('使用 POST /v1/orders 创建待支付订单。')).toBeVisible()
  expect(scopeButton()).toBeDisabled()
  fetcher.mockImplementationOnce(async (url, init) => {
    expect(url).toBe(`${matchBase}/runs/run-1/selection`)
    expect(init?.method).toBe('PATCH')
    const next = matchRun({ draftRevision: 1, selections: { create: null }, eligibleScenarioIds: [] })
    snapshot = next
    return json({ draftRevision: 1, selections: next.selections, eligibleScenarioIds: [], repositoryReviews: {}, invalidations: [] })
  })
  await user.click(screen.getByRole('button', { name: '取消选择' }))
  expect(await screen.findByRole('button', { name: '选用此接口' })).toBeEnabled()
  expect(body(1)).toMatchObject({ expectedDraftRevision: 0, changes: [{ actionId: 'create', selection: null }], repositoryReviews: [] })
  fetcher.mockImplementationOnce(async () => {
    const next = matchRun({ draftRevision: 2, selections: { create: selectCreate(1, 'candidate') } })
    snapshot = next
    return json({ draftRevision: 2, selections: next.selections, eligibleScenarioIds: ['sc-create'], repositoryReviews: {}, invalidations: [] })
  })
  await user.click(screen.getByRole('button', { name: '选用此接口' }))
  await screen.findByText('候选选择')
  await user.click(screen.getByRole('checkbox', { name: '仅生成所选独立场景' }))
  expect(scopeButton()).toBeDisabled()
  await user.click(screen.getByRole('checkbox', { name: '创建待支付订单' }))
  expect(screen.getByText('本次排除 · 取消待支付订单')).toBeVisible()
  extractionReply('extract-attempt-1')
  await user.click(scopeButton())
  await waitFor(() => expect(props.onOpenExtraction).toHaveBeenCalledWith({ attemptId: 'extract-attempt-1', confirmationId: 'confirmation-1' }))
  expect(body(5)).toMatchObject({ expectedDraftRevision: 2, candidateId: 'candidate-1', connectionId: 'personal-llm',
    scenarioIds: ['sc-create'], acknowledgeExcludedScenarioIds: ['sc-cancel'] })
})

it.each([
  { initialFilter: '全部', destination: '原控件' },
  { initialFilter: '待补齐', destination: '原控件' },
  { initialFilter: '待补齐', destination: '仓库按钮' },
  { initialFilter: '待补齐', destination: '场景收起' },
])('在$initialFilter按动作补选接口并复核（等待补选回执时焦点移至$destination）', async ({ initialFilter, destination }) => {
  const partial = matchRun({
    coverageToken: 'partial-token', eligibleScenarioIds: [],
    actionMatches: matchRun().actionMatches.map(item => ({ ...item, matchStatus: 'search_incomplete', preselectedRef: null })),
    repositories: [{ name: '订单服务', status: 'complete' }, { name: '支付服务', status: 'failed' }],
    selections: {},
  })
  snapshot = partial
  const mockList = <T,>(items: T[]) => Object.assign([...items], { items, total: items.length })
  vi.spyOn(interfaceLibraryApi, 'getRequirementSoftwareRepositories').mockResolvedValue(mockList([{
    requirementId: 'req', softwareRepositoryId: 'repo-order', softwareRepositoryName: '订单服务',
  } as never]))
  const manual = {
    ...createInterface(4), interfaceId: 'if-manual', name: '手工订单接口', path: '/orders/manual',
    version: 4, definitionDigest: 'manual-digest-v4', responseStatus: 201, headers: [], pathParams: [], queryParams: [],
  }
  vi.spyOn(interfaceLibraryApi, 'getSoftwareRepositoryApiInterfaces').mockResolvedValue(mockList([manual as never]))
  vi.spyOn(interfaceLibraryApi, 'getApiInterface').mockResolvedValue(manual as never)
  const { props } = mount()
  const user = userEvent.setup()
  await waitFor(() => expect(screen.getByText('1 个仓库查询失败')).toBeVisible())
  await user.click(screen.getByRole('button', { name: '查看仓库状态（2）' }))
  expect(screen.getByText('支付服务')).toBeVisible()
  expect(screen.getByText('查询失败')).toBeVisible()
  await filterCoverage(initialFilter)
  await openScenario()
  expect(screen.getByRole('checkbox', { name: '已复核此场景的软件仓库覆盖范围' })).toBeDisabled()
  const supplement = screen.getByRole('button', { name: '从接口库补选' })
  supplement.focus()
  await user.keyboard('{Enter}')
  const picker = (await screen.findByText('为「创建订单」补选接口')).closest<HTMLElement>('[role=dialog]')!
  expect(within(picker).queryByText('全选筛选结果')).not.toBeInTheDocument()
  await user.click(within(picker).getByRole('combobox', { name: '选择接口' }))
  await user.click(await screen.findByText('POST /orders/manual · 订单服务'))
  await within(picker).findByText('手工订单接口')
  const releaseSupplement = deferDraftReply(() => {
    snapshot = { ...partial, draftRevision: 1, selections: {
      create: { interfaceId: 'if-manual', recordVersion: 4, definitionDigest: 'manual-digest-v4', origin: 'manual_supplement' },
    } }
    return draftResponse(snapshot)
  })
  within(picker).getByRole('button', { name: '保存选择' }).focus()
  await user.keyboard('{Enter}')
  let movedFocus: HTMLElement | undefined
  if (destination !== '原控件') {
    await waitFor(() => expect(supplement).toBeDisabled())
    movedFocus = await moveDraftFocus(user, destination)
  }
  releaseSupplement()
  if (initialFilter === '待补齐') {
    await waitFor(() => expect(coverageTable().queryByRole('rowheader', { name: '创建待支付订单' })).not.toBeInTheDocument())
    await waitFor(() => expect(destination === '仓库按钮' ? movedFocus : coverageFilter(initialFilter)).toHaveFocus())
  } else {
    await waitFor(() => expect(supplement).toHaveAccessibleName('从接口库更换'))
    await waitFor(() => expect(supplement).toHaveFocus())
  }
  await filterCoverage('待复核')
  await openScenario()
  expect(screen.getByText('人工补选')).toBeVisible()
  expect(coverageTable().getByRole('rowheader', { name: '创建待支付订单' })).toBeVisible()
  expect(coverageTable().queryByRole('rowheader', { name: '取消待支付订单' })).not.toBeInTheDocument()
  expect(scopeButton()).toBeDisabled()
  expect(body(1)).toMatchObject({ changes: [{ actionId: 'create', selection: {
    interfaceId: 'if-manual', recordVersion: 4, definitionDigest: 'manual-digest-v4', origin: 'manual_supplement',
  } }] })
  fetcher.mockImplementationOnce(async () => {
    snapshot = { ...partial, selections: (snapshot as typeof partial).selections, draftRevision: 2,
      repositoryReviews: { 'sc-create': 'partial-token' }, eligibleScenarioIds: ['sc-create'] }
    return draftResponse(snapshot)
  })
  const review = screen.getByRole('checkbox', { name: '已复核此场景的软件仓库覆盖范围' })
  review.focus()
  await user.keyboard('[Space]')
  await waitFor(() => expect(coverageTable().getByText('没有符合该状态的场景。')).toBeVisible())
  await waitFor(() => expect(coverageFilter('待复核')).toHaveFocus())
  await filterCoverage('可生成')
  expect(coverageTable().queryByRole('button', { expanded: true })).not.toBeInTheDocument()
  await openScenario()
  expect(screen.getByRole('checkbox', { name: '已复核此场景的软件仓库覆盖范围' })).toBeChecked()
  expect(body(3)).toMatchObject({ expectedDraftRevision: 1, changes: [],
    repositoryReviews: [{ scenarioId: 'sc-create', coverageToken: 'partial-token', acknowledged: true }] })
  await user.click(screen.getByRole('checkbox', { name: '仅生成所选独立场景' }))
  await user.click(screen.getByRole('checkbox', { name: '创建待支付订单' }))
  extractionReply('extract-manual')
  await user.click(scopeButton())
  await waitFor(() => expect(props.onOpenExtraction).toHaveBeenCalledWith({ attemptId: 'extract-manual', confirmationId: 'confirmation-1' }))
  expect(body(5)).toMatchObject({ expectedDraftRevision: 2, scenarioIds: ['sc-create'], acknowledgeExcludedScenarioIds: ['sc-cancel'] })
})

it.each([
  { filter: '全部', destination: '原控件' },
  { filter: '全部', destination: '场景收起' },
  { filter: '待复核', destination: '原控件' },
  { filter: '待复核', destination: '仓库按钮' },
  { filter: '待复核', destination: '场景收起' },
])('复核回执恢复清单焦点（$filter，等待回执时焦点移至$destination）', async ({ filter, destination }) => {
  const run = matchRun({ scenarios: matchRun().scenarios.slice(0, 1), coverageToken: 'partial', eligibleScenarioIds: [] })
  snapshot = run
  mount()
  await screen.findByRole('table', { name: '场景覆盖清单' })
  await filterCoverage(filter)
  await openScenario()
  const review = await screen.findByRole('checkbox', { name: '已复核此场景的软件仓库覆盖范围' })
  const release = deferDraftReply(() => {
    snapshot = { ...run, draftRevision: 1, repositoryReviews: { 'sc-create': 'partial' }, eligibleScenarioIds: ['sc-create'] }
    return draftResponse(snapshot)
  })
  const user = userEvent.setup()
  review.focus()
  await user.keyboard('[Space]')
  await waitFor(() => expect(review).toBeDisabled())
  const focused = destination === '原控件' ? review : await moveDraftFocus(user, destination)
  release()
  if (filter === '待复核') {
    await waitFor(() => expect(coverageTable().getByText('没有符合该状态的场景。')).toBeVisible())
    await waitFor(() => expect(destination === '仓库按钮' ? focused : coverageFilter(filter)).toHaveFocus())
  } else {
    await waitFor(() => expect(review).toBeChecked())
    expect(focused).toHaveFocus()
  }
})

it('确认遇到过期直接引用先重新读草稿，再以同一 run 刷新来源并保留有效选择', async () => {
  const initial = matchRun({ scenarios: matchRun().scenarios.slice(0, 1), selections: { create: selectCreate(1, 'candidate') } })
  snapshot = initial
  mount()
  const user = userEvent.setup()
  await openScenario()
  await screen.findByText('候选选择')
  fetcher.mockResolvedValueOnce(json({ reason: 'direct_reference_changed', actionId: 'create' }, 409))
  await user.click(scopeButton())
  expect(await screen.findByText('目录中的直接引用已变化，请刷新匹配。')).toBeVisible()
  expect(scopeButton()).toBeDisabled()
  expect(screen.getByText('候选选择')).toBeVisible()
  fetcher.mockImplementationOnce(async (url) => {
    expect(url).toBe(`${matchBase}/runs/run-1/retry`)
    snapshot = { ...initial, runId: 'run-2', previousRunId: 'run-1', candidateId: 'candidate-2', draftRevision: 0 }
    return json({ runId: 'run-2', previousRunId: 'run-1', attemptId: 'run-2', status: 'queued', replayed: false })
  })
  await user.click(screen.getByRole('button', { name: '刷新匹配' }))
  await waitFor(() => expect(scopeButton()).toBeEnabled())
  expect(body(3)).toMatchObject({ connectionId: 'personal-llm', reason: 'refresh_sources' })
  expect(coverageTable().queryByRole('button', { expanded: true })).not.toBeInTheDocument()
  await openScenario()
  expect(await screen.findByText('候选选择')).toBeVisible()
})

it('网络故障后逐字重放确认体并进入原提取尝试', async () => {
  snapshot = matchRun({ scenarios: matchRun().scenarios.slice(0, 1) })
  const { props } = mount()
  const user = userEvent.setup()
  await showCreate()
  fetcher.mockRejectedValueOnce(new TypeError('网络连接中断'))
  await user.click(scopeButton())
  extractionReply('extract-attempt-original')
  await user.click(await screen.findByRole('button', { name: '重试上次请求' }))
  await waitFor(() => expect(props.onOpenExtraction).toHaveBeenCalledWith({ attemptId: 'extract-attempt-original', confirmationId: 'confirmation-1' }))
  expect(fetcher.mock.calls[1][1]?.body).toBe(fetcher.mock.calls[3][1]?.body)
  expect(methods()).toEqual(['GET', 'POST', 'GET', 'POST', 'GET'])
})

it('匹配开关关闭时显示手动入口并阻止重复发起', async () => {
  snapshot = null
  const { props } = mount()
  const user = userEvent.setup()
  const start = await screen.findByRole('button', { name: '开始匹配' })
  fetcher.mockImplementationOnce(async () => refreshGet()).mockResolvedValueOnce(json({ reason: 'api_interface_match_disabled', capability: 'api_interface_match/1.0' }, 409))
  await user.click(start)
  await screen.findByText('此阶段暂未启用。可使用手动选择接口。')
  expect(screen.queryByRole('button', { name: '开始匹配' })).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: '手动选择接口' }))
  expect(props.onManual).toHaveBeenCalledOnce()
})

it('生成开关关闭仍允许保存匹配草稿', async () => {
  snapshot = matchRun({ scenarios: matchRun().scenarios.slice(0, 1) })
  mount()
  await showCreate()
  fetcher.mockResolvedValueOnce(json({ reason: 'api_interface_match_disabled', capability: 'api_match_context/1.0' }, 409))
  await userEvent.click(scopeButton())
  await screen.findByText('此阶段暂未启用。可使用手动选择接口。')
  expect(scopeButton()).toBeDisabled()
  expect(screen.getByRole('button', { name: '取消选择' })).toBeEnabled()
})

it('无读权限时隐藏运行数据，无写权限时只展示草稿', async () => {
  fetcher.mockResolvedValueOnce(json({}, 403))
  const { unmount } = mount()
  await screen.findByText('当前账号无权执行此操作。')
  expect(screen.queryByText('创建待支付订单')).not.toBeInTheDocument()
  unmount()
  access.can.mockReturnValue(false)
  mount({ canWrite: false })
  await showCreate()
  expect(screen.queryByRole('button', { name: '取消选择' })).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: '确认并提取配置' })).not.toBeInTheDocument()
})

it('目录为空且无场景时保留手动入口，全仓查询失败提供重试', async () => {
  snapshot = matchRun({ scenarios: [], actionMatches: [], catalog: [], eligibleScenarioIds: [], selections: {},
    repositories: [{ name: '订单服务', status: 'empty' }] })
  const { unmount } = mount()
  await screen.findByText('材料中没有可供匹配的场景。')
  expect(screen.queryByRole('button', { name: '确认并提取配置' })).not.toBeInTheDocument()
  expect(screen.getByRole('button', { name: '手动选择接口' })).toBeEnabled()
  unmount()
  snapshot = { runId: 'run-1', attemptId: 'run-1', previousRunId: null, freshness: 'current', invalidations: [],
    status: 'failed', failureReason: 'repo_query_failed',
    repositories: [{ name: '订单服务', status: 'failed' }] }
  mount()
  await screen.findByText('所有有效软件仓库的接口查询均失败。')
  expect(screen.getByRole('button', { name: '重试匹配' })).toBeEnabled()
})

it('跨标签页修订冲突时刷新服务端草稿，不重放旧修订', async () => {
  mount()
  await showCreate()
  fetcher.mockImplementationOnce(async () => {
    snapshot = matchRun({ draftRevision: 3, selections: { create: selectCreate(1, 'candidate') } })
    return json({ reason: 'draft_revision_conflict', draftRevision: 3 }, 409)
  })
  await userEvent.click(screen.getByRole('button', { name: '取消选择' }))
  await screen.findByText('候选选择')
  expect(screen.queryByRole('button', { name: '重试上次请求' })).not.toBeInTheDocument()
  expect(methods()).toEqual(['GET', 'PATCH', 'GET'])
})

it('只选依赖其他场景的场景时不能确认，勾选依赖后才能确认', async () => {
  snapshot = matchRun({ eligibleScenarioIds: ['sc-create', 'sc-cancel'],
    selections: { create: selectCreate(), cancel: selectCreate(1, 'candidate') } })
  mount()
  await showCreate()
  await userEvent.click(screen.getByRole('checkbox', { name: '仅生成所选独立场景' }))
  await userEvent.click(screen.getByRole('checkbox', { name: '取消待支付订单' }))
  expect(scopeButton()).toBeDisabled()
  expect(screen.getByText('所选范围缺少依赖动作，请包含依赖场景或调整选择。')).toBeVisible()
  await userEvent.click(screen.getByRole('checkbox', { name: '创建待支付订单' }))
  expect(scopeButton()).toBeEnabled()
  expect(screen.getByText(/已选 2 个有效场景、1 个去重接口/)).toBeVisible()
})

it('按真实覆盖状态筛选，动作选齐但依赖未就绪仍不可生成', async () => {
  snapshot = matchRun({ eligibleScenarioIds: [], selections: { cancel: selectCreate() } })
  mount()
  await waitFor(() => expect(screen.getByRole('table', { name: '场景覆盖清单' })).toBeVisible())
  expect(screen.getByRole('button', { name: '创建待支付订单 · 补齐' })).toHaveAttribute('aria-expanded', 'false')
  await userEvent.click(screen.getByRole('button', { name: '查看仓库状态（1）' }))
  expect(screen.getByText('已查询')).toBeVisible()
  await filterCoverage('待补齐')
  expect(coverageTable().getByRole('rowheader', { name: '创建待支付订单' })).toBeVisible()
  expect(coverageTable().queryByRole('rowheader', { name: '取消待支付订单' })).not.toBeInTheDocument()
  await filterCoverage('待复核')
  const blocked = coverageTable().getByRole('rowheader', { name: '取消待支付订单' }).closest('tr')!
  expect(within(blocked).getByText('1/1')).toBeVisible()
  expect(within(blocked).getByText('待复核')).toBeVisible()
  await openScenario('取消待支付订单')
  await userEvent.click(screen.getByText('跨请求依赖（1）'))
  expect(screen.getByText(/创建订单 → 1. 取消订单 · 跨请求传值/)).toBeVisible()
  await filterCoverage('可生成')
  expect(coverageTable().getByText('没有符合该状态的场景。')).toBeVisible()
  expect(screen.getByText(/全部场景 · 当前选入 2 个场景/)).toBeVisible()
  expect(scopeButton()).toBeDisabled()
  expect(methods()).toEqual(['GET'])
})

it('已确认匹配可查看初始提取或重试最新失败尝试', async () => {
  snapshot = matchRun({ status: 'confirmed', confirmation: {
    confirmationId: 'confirmation-1', extractionAttemptId: 'original-extract', scopeDigest: 'scope-digest',
    latestExtractionAttempt: { attemptId: 'failed-extract', confirmationId: 'confirmation-1', status: 'failed', candidateId: null, errorMessage: '提取失败' },
  } })
  const { props } = mount({ failureAttemptId: 'failed-extract' })
  const user = userEvent.setup()
  await user.click(await screen.findByRole('button', { name: '查看接口配置提取' }))
  expect(props.onOpenExtraction).toHaveBeenCalledWith({ attemptId: 'failed-extract', confirmationId: 'confirmation-1' })
  extractionReply('retried-extract')
  await user.click(screen.getByRole('button', { name: '重试配置提取' }))
  await waitFor(() => expect(props.onOpenExtraction).toHaveBeenLastCalledWith({ attemptId: 'retried-extract', confirmationId: 'confirmation-1' }))
  expect(body(1)).toMatchObject({ failedAttemptId: 'failed-extract', connectionId: 'personal-llm' })
})


it('确认前版本变化后标记原动作版本并保留其他有效选择', async () => {
  const before = matchRun({ eligibleScenarioIds: ['sc-create', 'sc-cancel'],
    selections: { create: selectCreate(), cancel: { ...selectCreate(1, 'manual_supplement'), interfaceId: 'if-cancel' } } })
  snapshot = before
  vi.spyOn(interfaceLibraryApi, 'getApiInterface').mockResolvedValue({
    ...createInterface(1), interfaceId: 'if-cancel', version: 1, name: '独立取消接口',
  } as never)
  mount()
  await showCreate()
  fetcher.mockImplementationOnce(async () => {
    snapshot = { ...before, freshness: 'needs_review', eligibleScenarioIds: [],
      invalidations: [{ reason: 'interface_version_changed', actionId: 'create', interfaceId: 'if-create', expectedVersion: 1, actualVersion: 2 }] }
    return json({ reason: 'interface_version_changed', interfaceId: 'if-create' }, 409)
  })
  await userEvent.click(scopeButton())
  expect(await screen.findByText('接口定义版本已变化，请复核最新定义。 v1 → v2')).toBeVisible()
  expect(scopeButton()).toBeDisabled()
  await userEvent.click(screen.getByRole('button', { name: /取消待支付订单 ·/ }))
  expect(await screen.findByText(/已选 独立取消接口/)).toBeVisible()
  expect(screen.getByRole('button', { name: '刷新匹配' })).toBeEnabled()
})

it('畸形读回保留预选草稿且锁写', async () => {
  mount()
  await showCreate()
  fetcher.mockResolvedValueOnce(json({ reason: 'draft_revision_conflict' }, 409))
    .mockResolvedValueOnce(new Response('<html>proxy</html>', { status: 200 }))
  await userEvent.click(screen.getByRole('button', { name: '取消选择' }))
  await screen.findByRole('button', { name: '重试读取' })
  expect(screen.getByText('预选')).toBeVisible()
  expect(screen.queryByRole('button', { name: '开始匹配' })).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: '取消选择' })).not.toBeInTheDocument()
})

it.each([
  () => new Response('<html>proxy</html>', { status: 200 }),
  () => json({ extractionAttemptId: 'other-attempt' }),
  () => { throw new TypeError('网络连接中断') },
])('确认结果未知时关闭重开仍可逐字重放', async reply => {
  snapshot = matchRun({ scenarios: matchRun().scenarios.slice(0, 1) })
  const { unmount, props, client } = mount()
  await showCreate()
  fetcher.mockImplementationOnce(async () => reply())
  await userEvent.click(scopeButton())
  await screen.findByRole('button', { name: '重试上次请求' })
  expect(props.onOpenExtraction).not.toHaveBeenCalled()
  const original = fetcher.mock.calls.find(([, init]) => init?.method === 'POST')?.[1]?.body
  unmount()
  const reopened = mount({}, client)
  const replay = await screen.findByRole('button', { name: '重试上次请求' })
  expect(scopeButton()).toBeDisabled()
  extractionReply('extract-attempt-original')
  await userEvent.click(replay)
  await waitFor(() => expect(reopened.props.onOpenExtraction).toHaveBeenCalled())
  expect(fetcher.mock.calls.filter(([, init]) => init?.method === 'POST').map(([, init]) => init?.body)).toEqual([original, original])
})

it('开始匹配前复查其他标签页是否已创建运行', async () => {
  snapshot = null
  mount()
  const start = await screen.findByRole('button', { name: '开始匹配' })
  snapshot = matchRun()
  await userEvent.click(start)
  await showCreate()
  expect(methods()).not.toContain('POST')
})

it('键盘空格和 Enter 切换场景，关闭补选后焦点返回动作按钮', async () => {
  vi.spyOn(interfaceLibraryApi, 'getRequirementSoftwareRepositories').mockResolvedValue([] as never)
  mount()
  const user = userEvent.setup()
  const panel = await screen.findByRole('button', { name: /取消待支付订单 ·/ })
  expect(panel).toHaveAttribute('aria-expanded', 'false')
  panel.focus()
  await user.keyboard('[Space]')
  expect(panel).toHaveAttribute('aria-expanded', 'true')
  await user.keyboard('{Enter}')
  expect(panel).toHaveAttribute('aria-expanded', 'false')
  await user.keyboard('{Enter}')
  const action = screen.getByRole('region', { name: '1. 取消订单' })
  const trigger = within(action).getByRole('button', { name: '从接口库补选' })
  trigger.focus()
  await user.keyboard('{Enter}')
  const dialog = (await screen.findByText('为「取消订单」补选接口')).closest<HTMLElement>('[role=dialog]')!
  within(dialog).getByRole('button', { name: /返\s*回/ }).focus()
  await user.keyboard('{Enter}')
  await waitFor(() => expect(trigger).toHaveFocus())
})

it('检索截断导致无场景时提示待复核，完整空结果说明无场景', async () => {
  snapshot = matchRun({ scenarios: [], actionMatches: [], catalog: [], eligibleScenarioIds: [], selections: {},
    coverageToken: 'limited-scope', repositories: [{ name: '订单服务', status: 'limited' }] })
  mount()
  expect(await screen.findByText('检索范围不完整，暂未返回可供匹配的场景。')).toBeInTheDocument()
  await waitFor(() => expect(screen.getByText('1 个仓库超出检索上限')).toBeVisible())
  await userEvent.click(screen.getByRole('button', { name: '查看仓库状态（1）' }))
  expect(screen.getByText('订单服务')).toBeVisible()
  expect(screen.getByText('超出检索上限')).toBeVisible()
  expect(screen.queryByText('材料中没有可供匹配的场景。')).not.toBeInTheDocument()
})

it('回执身份不匹配时保留重放，且其他账号和需求看不到待确认命令', async () => {
  snapshot = matchRun({ scenarios: matchRun().scenarios.slice(0, 1) })
  const first = mount()
  await showCreate()
  extractionReply('wrong-attempt', { requirementId: 'other-req' })
  await userEvent.click(scopeButton())
  await screen.findByRole('button', { name: '重试上次请求' })
  expect(first.props.onOpenExtraction).not.toHaveBeenCalled()
  first.unmount()
  const otherActor = mount({ actorId: 'actor-2' }, first.client)
  await showCreate()
  expect(screen.queryByRole('button', { name: '重试上次请求' })).not.toBeInTheDocument()
  otherActor.unmount()
  fetcher.mockImplementationOnce(async () => refreshGet())
  const otherRequirement = mount({ requirementId: 'other-req' }, first.client)
  await showCreate()
  expect(screen.queryByRole('button', { name: '重试上次请求' })).not.toBeInTheDocument()
  otherRequirement.unmount()
  mount({}, first.client)
  expect(await screen.findByRole('button', { name: '重试上次请求' })).toBeInTheDocument()
})

it('手动提取的失败不会为自动确认打开重试', async () => {
  snapshot = matchRun({ status: 'confirmed', confirmation: {
    confirmationId: 'confirmation-1', extractionAttemptId: 'extract-1', scopeDigest: 'digest',
    latestExtractionAttempt: { attemptId: 'manual-failed', status: 'failed', candidateId: null,
      confirmationId: null, errorMessage: '配置提取未完成' },
  } })
  const { props } = mount({ failureAttemptId: 'manual-failed' })
  const view = await screen.findByRole('button', { name: '查看接口配置提取' })
  expect(screen.queryByRole('button', { name: '重试配置提取' })).not.toBeInTheDocument()
  await userEvent.click(view)
  expect(props.onOpenExtraction).toHaveBeenCalledWith({ attemptId: 'extract-1', confirmationId: 'confirmation-1' })
})


it('首次启动遇到锁内冲突时按控制面返回的 runId 读取草稿', async () => {
  snapshot = null
  mount()
  const start = await screen.findByRole('button', { name: '开始匹配' })
  fetcher.mockImplementationOnce(async () => refreshGet()).mockImplementationOnce(async () => {
    snapshot = matchRun()
    return json({ reason: 'editable_run_exists', runId: 'run-1' }, 409)
  }).mockImplementationOnce(async url => {
    expect(url).toBe(`${matchBase}/runs/run-1`)
    return refreshGet()
  })
  await userEvent.click(start)
  expect(await showCreate()).toBeVisible()
  expect(fetcher.mock.calls.filter(([, init]) => init?.method === 'POST')).toHaveLength(1)
  expect(screen.queryByRole('button', { name: '开始匹配' })).not.toBeInTheDocument()
})

it('按控端形状读取没有 stateTransition 的候选，重开后能确认恢复的草稿', async () => {
  const run = matchRun({ scenarios: matchRun().scenarios.slice(0, 1) })
  Reflect.deleteProperty(run.scenarios[0].actions[0], 'stateTransition')
  snapshot = run
  const first = mount()
  expect(await showCreate()).toBeInTheDocument()
  first.unmount()
  snapshot = { ...run, draftRevision: 4, selections: { create: selectCreate(1, 'candidate') } }
  const reopened = mount({}, first.client)
  await openScenario()
  await screen.findByText('候选选择')
  extractionReply('extract-saved')
  await userEvent.click(scopeButton())
  await waitFor(() => expect(reopened.props.onOpenExtraction).toHaveBeenCalledWith({
    attemptId: 'extract-saved', confirmationId: 'confirmation-1',
  }))
  const sent = fetcher.mock.calls.find(([, init]) => init?.method === 'POST')
  expect(JSON.parse(String(sent?.[1]?.body))).toMatchObject({ expectedDraftRevision: 4 })
})

it.each([
  ['original-extract', { requestId: undefined }],
  ['unproven-extract', { requirementId: undefined }],
  ['unproven-extract', { candidateId: 'other-candidate' }],
  ['unproven-extract', { confirmationId: 'other-confirmation' }],
  ['unproven-extract', { requestId: 'other-command' }],
  ['failed-extract', {}],
  ['original-extract', {}],
])('旧式重试或身份不一致的回执保留原请求 %s %o', async (attemptId, extra) => {
  snapshot = matchRun({ status: 'confirmed', confirmation: {
    confirmationId: 'confirmation-1', extractionAttemptId: 'original-extract', scopeDigest: 'scope-digest',
    latestExtractionAttempt: { attemptId: 'failed-extract', confirmationId: 'confirmation-1',
      status: 'failed', candidateId: null, errorMessage: '提取失败' },
  } })
  const { props } = mount()
  const retry = await screen.findByRole('button', { name: '重试配置提取' })
  extractionReply(attemptId, extra)
  await userEvent.click(retry)
  const replay = await screen.findByRole('button', { name: '重试上次请求' })
  await waitFor(() => expect(replay).toBeEnabled())
  expect(props.onOpenExtraction).not.toHaveBeenCalled()
  extractionReply('fresh-extract')
  await userEvent.click(replay)
  await waitFor(() => expect(props.onOpenExtraction).toHaveBeenCalledWith({
    attemptId: 'fresh-extract', confirmationId: 'confirmation-1',
  }))
  expect(body(1)).toEqual(body(3))
})

it.each([null, { to: '完成' }])('允许合法状态变化投影 %o', async stateTransition => {
  const run = matchRun()
  run.scenarios[0].actions[0].stateTransition = stateTransition
  snapshot = run
  mount()
  await showCreate()
  expect(screen.queryByRole('button', { name: '重试读取' })).not.toBeInTheDocument()
})

it('仍拒绝畸形状态变化投影', async () => {
  const run = matchRun()
  Object.assign(run.scenarios[0].actions[0], { stateTransition: { to: 123 } })
  snapshot = run
  mount()
  await screen.findByRole('button', { name: '重试读取' })
  expect(screen.queryByText('预选')).not.toBeInTheDocument()
})
