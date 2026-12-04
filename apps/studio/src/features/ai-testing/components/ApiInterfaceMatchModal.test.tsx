import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { TestThemeProvider } from '@/test/TestThemeProvider'
import { interfaceLibraryApi } from '@/features/interface-library/api/interfaceLibrary.api'
import { createInterface, matchBase, matchRun, selectCreate } from '../__fixtures__/apiInterfaceMatch'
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

function mount(overrides: Partial<Parameters<typeof ApiInterfaceMatchModal>[0]> = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  clients.push(client)
  const props = {
    projectId: 'project', requirementId: 'req', canWrite: true, busy: false,
    onOpenExtraction: vi.fn(), onClose: vi.fn(), onManual: vi.fn(), ...overrides,
  }
  const result = render(<TestThemeProvider><QueryClientProvider client={client}>
    <ApiInterfaceMatchModal {...props} />
  </QueryClientProvider></TestThemeProvider>)
  return { ...result, props }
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
  fetcher.mockImplementationOnce(async (url, init) => {
    expect(url).toBe(`${matchBase}/runs`)
    expect(init?.method).toBe('POST')
    snapshot = { runId: 'run-1', attemptId: 'run-1', previousRunId: null, status: 'queued', freshness: 'current', repositories: [], invalidations: [] }
    return json({ runId: 'run-1', attemptId: 'run-1', status: 'queued', replayed: false })
  })
  await user.click(screen.getByRole('button', { name: '开始匹配' }))
  await screen.findByText('等待匹配')
  expect(body(1)).toEqual({ requestId: expect.stringMatching(/^[\da-f-]{36}$/), connectionId: 'personal-llm' })
  unmount()
  mount()
  await screen.findByText('等待匹配')
  snapshot = matchRun()
  expect(await screen.findByText('匹配完成，待确认', {}, { timeout: 3500 })).toBeVisible()
})

it('显示证据，取消预选并从服务端恢复草稿，然后显式确认独立场景', async () => {
  const { props } = mount()
  const user = userEvent.setup()
  await screen.findByText('预选')
  await user.click(screen.getByText('匹配依据与字段差异'))
  expect(screen.getByText('使用 POST /v1/orders 创建待支付订单。')).toBeVisible()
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
  fetcher.mockResolvedValueOnce(json({ confirmationId: 'confirmation-1', status: 'extract_queued', extractionAttemptId: 'extract-attempt-1', replayed: true }))
  await user.click(scopeButton())
  await waitFor(() => expect(props.onOpenExtraction).toHaveBeenCalledWith('extract-attempt-1'))
  expect(body(5)).toMatchObject({ expectedDraftRevision: 2, candidateId: 'candidate-1', connectionId: 'personal-llm',
    scenarioIds: ['sc-create'], acknowledgeExcludedScenarioIds: ['sc-cancel'] })
})

it('按动作补选一个接口，使用当前定义摘要，并逐场景保存部分仓复核', async () => {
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
  mount()
  const user = userEvent.setup()
  await screen.findByText('支付服务 · 查询失败')
  expect(screen.getByRole('checkbox', { name: '已复核此场景的软件仓库覆盖范围' })).toBeDisabled()
  await user.click(screen.getByRole('button', { name: '从接口库补选' }))
  const picker = (await screen.findByText('为「创建订单」补选接口')).closest<HTMLElement>('[role=dialog]')!
  expect(within(picker).queryByText('全选筛选结果')).not.toBeInTheDocument()
  await user.click(within(picker).getByRole('combobox', { name: '选择接口' }))
  await user.click(await screen.findByText('POST /orders/manual · 订单服务'))
  await within(picker).findByText('手工订单接口')
  fetcher.mockImplementationOnce(async () => {
    snapshot = { ...partial, draftRevision: 1, selections: {
      create: { interfaceId: 'if-manual', recordVersion: 4, definitionDigest: 'manual-digest-v4', origin: 'manual_supplement' },
    } }
    return draftResponse(snapshot)
  })
  await user.click(within(picker).getByRole('button', { name: '保存选择' }))
  await screen.findByText('人工补选')
  expect(body(1)).toMatchObject({ changes: [{ actionId: 'create', selection: {
    interfaceId: 'if-manual', recordVersion: 4, definitionDigest: 'manual-digest-v4', origin: 'manual_supplement',
  } }] })
  fetcher.mockImplementationOnce(async () => {
    snapshot = { ...partial, selections: (snapshot as typeof partial).selections, draftRevision: 2,
      repositoryReviews: { 'sc-create': 'partial-token' }, eligibleScenarioIds: ['sc-create'] }
    return draftResponse(snapshot)
  })
  const review = screen.getByRole('checkbox', { name: '已复核此场景的软件仓库覆盖范围' })
  await user.click(review)
  await waitFor(() => expect(review).toBeChecked())
  expect(body(3)).toMatchObject({ expectedDraftRevision: 1, changes: [],
    repositoryReviews: [{ scenarioId: 'sc-create', coverageToken: 'partial-token', acknowledged: true }] })
})

it('确认遇到过期直接引用先重新读草稿，再以同一 run 刷新来源并保留有效选择', async () => {
  const initial = matchRun({ scenarios: matchRun().scenarios.slice(0, 1), selections: { create: selectCreate(1, 'candidate') } })
  snapshot = initial
  mount()
  const user = userEvent.setup()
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
  expect(screen.getByText('候选选择')).toBeVisible()
})

it('网络故障后逐字重放确认体并进入原提取尝试', async () => {
  snapshot = matchRun({ scenarios: matchRun().scenarios.slice(0, 1) })
  const { props } = mount()
  const user = userEvent.setup()
  await screen.findByText('预选')
  fetcher.mockRejectedValueOnce(new TypeError('网络连接中断'))
  await user.click(scopeButton())
  fetcher.mockResolvedValueOnce(json({ confirmationId: 'confirmation-1', extractionAttemptId: 'extract-attempt-original', status: 'extract_queued', replayed: true }))
  await user.click(await screen.findByRole('button', { name: '重试上次请求' }))
  await waitFor(() => expect(props.onOpenExtraction).toHaveBeenCalledWith('extract-attempt-original'))
  expect(fetcher.mock.calls[1][1]?.body).toBe(fetcher.mock.calls[3][1]?.body)
  expect(methods()).toEqual(['GET', 'POST', 'GET', 'POST', 'GET'])
})

it('匹配开关关闭时显示手动入口并阻止重复发起', async () => {
  snapshot = null
  const { props } = mount()
  const user = userEvent.setup()
  const start = await screen.findByRole('button', { name: '开始匹配' })
  fetcher.mockResolvedValueOnce(json({ reason: 'api_interface_match_disabled', capability: 'api_interface_match/1.0' }, 409))
  await user.click(start)
  await screen.findByText('此阶段暂未启用。可使用手动选择接口。')
  expect(screen.queryByRole('button', { name: '开始匹配' })).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: '手动选择接口' }))
  expect(props.onManual).toHaveBeenCalledOnce()
})

it('生成开关关闭仍允许保存匹配草稿', async () => {
  snapshot = matchRun({ scenarios: matchRun().scenarios.slice(0, 1) })
  mount()
  await screen.findByText('预选')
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
  await screen.findByText('预选')
  expect(screen.queryByRole('button', { name: '取消选择' })).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: '确认并提取配置' })).not.toBeInTheDocument()
})

it('目录为空且无场景时保留手动入口，全仓查询失败提供重试', async () => {
  snapshot = matchRun({ scenarios: [], actionMatches: [], catalog: [], eligibleScenarioIds: [],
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
  await screen.findByText('预选')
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
  await screen.findByText('预选')
  await userEvent.click(screen.getByRole('checkbox', { name: '仅生成所选独立场景' }))
  await userEvent.click(screen.getByRole('checkbox', { name: '取消待支付订单' }))
  expect(scopeButton()).toBeDisabled()
  expect(screen.getByText('所选范围缺少依赖动作，请包含依赖场景或调整选择。')).toBeVisible()
  await userEvent.click(screen.getByRole('checkbox', { name: '创建待支付订单' }))
  expect(scopeButton()).toBeEnabled()
  expect(screen.getByText(/已选 2 个场景、1 个去重接口/)).toBeVisible()
})

it('已确认匹配可查看初始提取或重试最新失败尝试', async () => {
  snapshot = matchRun({ status: 'confirmed', confirmation: {
    confirmationId: 'confirmation-1', extractionAttemptId: 'original-extract', scopeDigest: 'scope-digest',
  } })
  const { props } = mount({ failureAttemptId: 'failed-extract' })
  const user = userEvent.setup()
  await user.click(await screen.findByRole('button', { name: '查看接口配置提取' }))
  expect(props.onOpenExtraction).toHaveBeenCalledWith('original-extract')
  fetcher.mockImplementationOnce(async (url) => {
    expect(url).toBe(`${matchBase}/confirmations/confirmation-1/retry-extraction`)
    return json({ confirmationId: 'confirmation-1', extractionAttemptId: 'retried-extract', status: 'extract_queued', replayed: false })
  })
  await user.click(screen.getByRole('button', { name: '重试配置提取' }))
  await waitFor(() => expect(props.onOpenExtraction).toHaveBeenLastCalledWith('retried-extract'))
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
  await screen.findByText('预选')
  fetcher.mockImplementationOnce(async () => {
    snapshot = { ...before, freshness: 'needs_review', eligibleScenarioIds: [],
      invalidations: [{ reason: 'interface_version_changed', actionId: 'create', interfaceId: 'if-create', expectedVersion: 1, actualVersion: 2 }] }
    return json({ reason: 'interface_version_changed', interfaceId: 'if-create' }, 409)
  })
  await userEvent.click(scopeButton())
  expect(await screen.findByText('接口定义版本已变化，请复核最新定义。 v1 → v2')).toBeVisible()
  expect(scopeButton()).toBeDisabled()
  await userEvent.click(screen.getByRole('button', { name: /取消待支付订单 · 必需动作/ }))
  expect(await screen.findByText(/已选 独立取消接口/)).toBeVisible()
  expect(screen.getByRole('button', { name: '刷新匹配' })).toBeEnabled()
})
