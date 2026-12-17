import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterAll, afterEach, beforeAll, beforeEach, expect, it, vi } from 'vitest'
import { useWorkbenchStore } from '@/domain/projects/store/workbench.store'
import { useAuthStore } from '@/features/auth/store/auth.store'
import type { GenerationChain } from '@/features/ai-testing/api/generationChain.api'
import type {
  InterfaceConfigAttempt,
  InterfaceConfigCandidate,
  InterfaceConfigCurrent,
  InterfaceConfigSummary,
} from '@/features/ai-testing/api/interfaceConfig.api'
import { TestThemeProvider } from '@/test/TestThemeProvider'
import { AppErrorBoundary } from '../providers/AppErrorBoundary'
import { RequirementDetailPage } from './RequirementDetailPage'

const REQUIREMENT_ID = '9ba11e14-c897-43eb-b4e6-751182ade411'
const SPRINT_ID = 'sprint-53'
const PROJECT_ID = 'project-53'

const clients: QueryClient[] = []
const stopFlowDragInJsdom = (event: MouseEvent) => {
  if ((event.target as Element).closest('.react-flow__node button, .gc-flow-group')) event.stopPropagation()
}

beforeAll(() => {
  document.addEventListener('mousedown', stopFlowDragInJsdom, true)
  vi.stubGlobal('DOMMatrixReadOnly', class { m22 = 1 })
  Object.defineProperty(Element.prototype, 'getTotalLength', { configurable: true, value: () => 32 })
  vi.stubGlobal('ResizeObserver', class {
    callback: ResizeObserverCallback
    constructor(callback: ResizeObserverCallback) { this.callback = callback }
    observe(target: Element) {
      queueMicrotask(() => this.callback(
        [{ target, contentRect: { width: 180, height: 100 } } as ResizeObserverEntry],
        this as unknown as ResizeObserver,
      ))
    }
    unobserve() {}
    disconnect() {}
  })
})

beforeEach(() => {
  vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockReturnValue(180)
  vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockReturnValue(100)
})

afterAll(() => {
  document.removeEventListener('mousedown', stopFlowDragInJsdom, true)
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  delete (Element.prototype as { getTotalLength?: () => number }).getTotalLength
})

afterEach(() => {
  cleanup()
  clients.forEach(client => client.clear())
  clients.length = 0
  vi.restoreAllMocks()
  useWorkbenchStore.setState({ activeProjectId: undefined })
  useAuthStore.setState({ user: null, token: null })
})

function jsonResponse(data: unknown, status = 200) {
  return new Response(
    JSON.stringify({ code: status === 200 ? 0 : status, message: status === 200 ? 'ok' : 'error', data }),
    { status, headers: { 'Content-Type': 'application/json' } },
  )
}

function buildChains(apiConfigured: boolean): GenerationChain[] {
  return [
    {
      kind: 'requirement_analysis',
      label: '需求分析',
      configured: true,
      candidateMode: true,
      pendingCandidateCount: 0,
      stages: [{ stage: 'extracting_text', label: '材料整理', order: 0, state: 'approved', upstreamStages: [] }],
    },
    {
      kind: 'function',
      label: '功能测试',
      configured: true,
      candidateMode: true,
      pendingCandidateCount: 0,
      stages: [{ stage: 'requirement_analysis', label: '需求测试点', order: 0, state: 'approved', upstreamStages: [] }],
    },
    {
      kind: 'api',
      label: 'API 测试',
      configured: apiConfigured,
      candidateMode: apiConfigured,
      pendingCandidateCount: 0,
      stages: apiConfigured
        ? [
          { stage: 'interface_config', label: '接口配置', order: 0, state: 'not_started', upstreamStages: [] },
          { stage: 'interface_extract', label: '接口配置提取', order: 1, state: 'not_started', upstreamStages: ['interface_config'] },
        ]
        : [{ stage: 'interface_extract', label: '接口配置提取', order: 0, state: 'not_started', upstreamStages: [] }],
    },
    {
      kind: 'ui',
      label: 'UI 测试',
      configured: false,
      pendingCandidateCount: 0,
      stages: [{ stage: 'ui_surface', label: 'UI 元素盘点', order: 0, state: 'not_started', upstreamStages: [] }],
    },
  ]
}

type ScenarioOptions = {
  apiConfigured: boolean
  current: InterfaceConfigCurrent
  candidates?: InterfaceConfigSummary[]
  candidateDetails?: Record<string, InterfaceConfigCandidate>
  latestAttempt?: InterfaceConfigAttempt | null
}

function mountDetailRoute(options: ScenarioOptions) {
  const chains = buildChains(options.apiConfigured)
  const candidates = options.candidates ?? []
  const candidateDetails = options.candidateDetails ?? {}
  const errorSpy = vi.spyOn(console, 'error').mockImplementation(() => {})

  useAuthStore.setState({
    token: 'test-token',
    user: { userId: 'actor-53', username: 'tester', displayName: '测试成员', role: 'user', status: 'active' } as never,
  })

  vi.spyOn(globalThis, 'fetch').mockImplementation(async input => {
    const url = new URL(String(input), 'http://localhost')
    const pathname = url.pathname
    const configPrefix = `/v1/requirements/${REQUIREMENT_ID}/generation/api/stages/interface_config`

    if (pathname === `/v1/requirements/${REQUIREMENT_ID}`) {
      return jsonResponse({
        requirementId: REQUIREMENT_ID,
        sprintId: SPRINT_ID,
        name: '需求详情接口配置回归验证',
        documentType: 'docx',
        documentFilename: 'prd.docx',
      })
    }
    if (pathname === `/v1/sprints/${SPRINT_ID}`) {
      return jsonResponse({ sprintId: SPRINT_ID, projectId: PROJECT_ID, name: '回归迭代' })
    }
    if (pathname === `/v1/projects/${PROJECT_ID}`) {
      return jsonResponse({ projectId: PROJECT_ID, role: 'owner', permissions: ['read', 'write', 'execute', 'review'] })
    }
    if (pathname === `/v1/requirements/${REQUIREMENT_ID}/generation`) {
      return jsonResponse({ chains })
    }
    if (pathname.startsWith(`/v1/requirements/${REQUIREMENT_ID}/generation/`)) {
      const rest = pathname.slice(`/v1/requirements/${REQUIREMENT_ID}/generation/`.length)
      const matchedChain = chains.find(chain => chain.kind === rest)
      if (matchedChain) return jsonResponse(matchedChain)
    }
    if (pathname === `${configPrefix}/current`) return jsonResponse(options.current)
    if (pathname === `${configPrefix}/candidates`) {
      return jsonResponse({ items: candidates, total: candidates.length, page: 1, pageSize: 20 })
    }
    if (pathname.startsWith(`${configPrefix}/candidates/`)) {
      const candidateId = decodeURIComponent(pathname.slice(`${configPrefix}/candidates/`.length))
      const detail = candidateDetails[candidateId]
      return detail ? jsonResponse(detail) : jsonResponse({}, 404)
    }
    if (pathname === `${configPrefix}/attempts/latest`) {
      return jsonResponse({ attempt: options.latestAttempt ?? null })
    }
    if (pathname === `${configPrefix}/continuation`) {
      return jsonResponse({ continuation: null })
    }
    if (pathname.endsWith('/current')) {
      return jsonResponse({
        stage: 'current',
        currentToken: 'empty-token',
        candidateId: null,
        active: false,
        format: null,
        content: null,
        invalidatedAt: null,
        invalidatedReason: null,
      })
    }
    return jsonResponse({ items: [], total: 0, page: 1, pageSize: 20 })
  })

  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  clients.push(client)

  render(
    <TestThemeProvider>
      <QueryClientProvider client={client}>
        <AppErrorBoundary>
          <MemoryRouter initialEntries={[`/requirements/${REQUIREMENT_ID}`]}>
            <Routes>
              <Route path="/requirements/:requirementId" element={<RequirementDetailPage />} />
            </Routes>
          </MemoryRouter>
        </AppErrorBoundary>
      </QueryClientProvider>
    </TestThemeProvider>,
  )

  return { errorSpy }
}

function assertNoBoundaryCrash(errorSpy: { mock: { calls: unknown[][] } }) {
  expect(screen.queryByText('页面加载失败')).not.toBeInTheDocument()
  expect(screen.queryByText(/canGenerate is not defined/i)).not.toBeInTheDocument()
  const boundaryCalls = errorSpy.mock.calls.filter((args: unknown[]) => args[0] === 'Unhandled Studio render error')
  expect(boundaryCalls).toHaveLength(0)
}

function makeCandidate(overrides: Partial<InterfaceConfigCandidate> & Pick<InterfaceConfigCandidate, 'candidateId' | 'interfaceConfig'>): InterfaceConfigCandidate {
  return {
    snapshotId: `snap-${overrides.candidateId}`,
    candidateToken: `tok-${overrides.candidateId}`,
    currentAttemptId: `att-${overrides.candidateId}`,
    derivedFromCandidateId: null,
    disposition: 'available',
    generationMode: 'current',
    frozenAt: null,
    createdBy: 'actor-53',
    createdAt: '2026-12-11T10:00:00Z',
    isCurrent: false,
    format: 'json',
    content: '{}',
    editable: true,
    ...overrides,
  }
}

function makeSummary(candidate: InterfaceConfigCandidate): InterfaceConfigSummary {
  return {
    candidateId: candidate.candidateId,
    snapshotId: candidate.snapshotId,
    candidateToken: candidate.candidateToken,
    currentAttemptId: candidate.currentAttemptId,
    derivedFromCandidateId: candidate.derivedFromCandidateId,
    disposition: candidate.disposition,
    generationMode: candidate.generationMode,
    frozenAt: candidate.frozenAt,
    createdBy: candidate.createdBy,
    createdAt: candidate.createdAt,
    isCurrent: candidate.isCurrent,
    interfaceCount: candidate.interfaceConfig.items.length,
  }
}

it('真实详情页链路进入未初始化 API 接口配置时正常渲染空态与阶段操作，不触发错误边界', async () => {
  const { errorSpy } = mountDetailRoute({
    apiConfigured: false,
    current: {
      stage: 'interface_config',
      currentToken: 'uninitialized',
      candidateId: null,
      active: false,
      format: null,
      content: null,
      invalidatedAt: null,
      invalidatedReason: null,
      capabilities: { unifiedEnabled: true, matchEnabled: true },
      legacySourceState: 'none',
    },
  })

  const user = userEvent.setup()
  await user.click(await screen.findByRole('button', { name: /开始\s*API 测试/ }))

  const dialog = await screen.findByRole('dialog', { name: '仓库画像 · 接口匹配' })
  expect(dialog).toBeVisible()
  const header = document.querySelector('.requirement-detail-header')
  expect(header).not.toBeNull()
  expect(within(header as HTMLElement).getByRole('heading', { name: '仓库画像' })).toBeInTheDocument()
  expect(within(header as HTMLElement).getByRole('radio', { name: '接口匹配' })).toBeChecked()
  expect(within(header as HTMLElement).getByRole('radio', { name: '仓库角色' })).not.toBeChecked()
  expect(within(dialog).queryByRole('region', { name: '仓库画像上下文' })).not.toBeInTheDocument()
  const emptyPanel = await within(dialog).findByLabelText('空接口配置')
  expect(within(emptyPanel).getByText('尚未配置需求接口')).toBeVisible()
  expect(within(emptyPanel).getByRole('button', { name: '重新匹配' })).toBeEnabled()
  expect(within(emptyPanel).getByRole('button', { name: '从接口库手动添加' })).toBeEnabled()
  expect(within(emptyPanel).getByRole('button', { name: '从空新建清单' })).toBeEnabled()

  const stageActions = await screen.findByLabelText('阶段操作')
  expect(within(stageActions).getByText('重新捕获并保存为新候选')).toBeVisible()
  expect(within(stageActions).getByRole('button', { name: '重新匹配' })).toBeEnabled()
  assertNoBoundaryCrash(errorSpy)
})

it('真实详情页链路切换至 0 命中空白候选时正常渲染空清单状态视图并禁用采用', async () => {
  const zeroHitCandidate = makeCandidate({
    candidateId: 'cand-zero-01',
    emptyFromCapture: true,
    interfaceConfig: { schemaVersion: 'api_interface_config/1.0', interfaceIds: [], items: [] },
  })
  const { errorSpy } = mountDetailRoute({
    apiConfigured: true,
    current: {
      stage: 'interface_config',
      currentToken: 'uninitialized',
      candidateId: null,
      active: false,
      format: null,
      content: null,
      invalidatedAt: null,
      invalidatedReason: null,
      capabilities: { unifiedEnabled: true, matchEnabled: true },
      legacySourceState: 'none',
    },
    candidates: [makeSummary(zeroHitCandidate)],
    candidateDetails: { 'cand-zero-01': zeroHitCandidate },
  })

  const user = userEvent.setup()
  await user.click(await screen.findByRole('button', { name: '选择API 测试分组' }))
  const dialog = await screen.findByRole('dialog', { name: '仓库画像 · 接口匹配' })
  await user.click(await screen.findByRole('button', { name: /候选 cand-zer/ }))

  const zeroPanel = await within(dialog).findByLabelText('零命中空态')
  expect(within(zeroPanel).getByText('本次自动捕获未命中关联接口（0 命中）')).toBeVisible()
  expect(within(zeroPanel).getByRole('button', { name: '重新匹配' })).toBeEnabled()

  const stageActions = await screen.findByLabelText('阶段操作')
  expect(within(stageActions).getByText('未捕获到接口，至少手动添加 1 个接口后才可采用。')).toBeVisible()
  expect(within(stageActions).getByRole('button', { name: '采用并生成接口用例' })).toBeDisabled()
  expect(within(stageActions).getByRole('button', { name: '重新匹配' })).toBeEnabled()
  assertNoBoundaryCrash(errorSpy)
})

it('真实详情页链路打开空白清单候选时正常渲染空白清单视图与操作区', async () => {
  const emptyListCandidate = makeCandidate({
    candidateId: 'cand-empty-01',
    createdAt: '2026-12-11T10:15:00Z',
    emptyFromCapture: false,
    interfaceConfig: { schemaVersion: 'api_interface_config/1.0', interfaceIds: [], items: [] },
  })
  const { errorSpy } = mountDetailRoute({
    apiConfigured: true,
    current: {
      stage: 'interface_config',
      currentToken: 'uninitialized',
      candidateId: null,
      active: false,
      format: null,
      content: null,
      invalidatedAt: null,
      invalidatedReason: null,
      capabilities: { unifiedEnabled: true, matchEnabled: true },
      legacySourceState: 'none',
    },
    candidates: [makeSummary(emptyListCandidate)],
    candidateDetails: { 'cand-empty-01': emptyListCandidate },
  })

  const user = userEvent.setup()
  await user.click(await screen.findByRole('button', { name: '选择API 测试分组' }))
  const dialog = await screen.findByRole('dialog', { name: '仓库画像 · 接口匹配' })
  await user.click(await screen.findByRole('button', { name: /候选 cand-emp/ }))

  const emptyListPanel = await within(dialog).findByLabelText('空白接口清单')
  expect(within(emptyListPanel).getByText('当前接口清单为空')).toBeVisible()
  expect(within(emptyListPanel).getByRole('button', { name: '从接口库手动添加' })).toBeEnabled()
  expect(within(emptyListPanel).getByRole('button', { name: '重新匹配' })).toBeEnabled()

  const stageActions = await screen.findByLabelText('阶段操作')
  expect(within(stageActions).getByText('当前已选接口清单为空，至少手动添加 1 个接口后才可采用。')).toBeVisible()
  expect(within(stageActions).getByRole('button', { name: '采用并生成接口用例' })).toBeDisabled()
  assertNoBoundaryCrash(errorSpy)
})

it('真实详情页链路遇到捕获失败态时正常渲染失败面板与重试操作', async () => {
  const { errorSpy } = mountDetailRoute({
    apiConfigured: true,
    current: {
      stage: 'interface_config',
      currentToken: 'uninitialized',
      candidateId: null,
      active: false,
      format: null,
      content: null,
      invalidatedAt: null,
      invalidatedReason: null,
      capabilities: { unifiedEnabled: true, matchEnabled: true },
      legacySourceState: 'none',
    },
    latestAttempt: {
      attemptId: 'att-fail-53',
      status: 'failed',
      errorCode: 'match_failed',
      errorMessage: '关联仓库接口查询超时',
      warnings: ['partial_catalog'],
    },
  })

  const user = userEvent.setup()
  await user.click(await screen.findByRole('button', { name: '选择API 测试分组' }))

  const dialog = await screen.findByRole('dialog', { name: '仓库画像 · 接口匹配' })
  const failedPanel = await within(dialog).findByLabelText('匹配失败状态')
  expect(within(failedPanel).getByText('自动捕获接口未完成')).toBeVisible()
  expect(within(failedPanel).getByText('关联仓库接口查询超时')).toBeVisible()
  expect(within(failedPanel).getByRole('button', { name: '一键重试匹配' })).toBeEnabled()

  const stageActions = await screen.findByLabelText('阶段操作')
  expect(within(stageActions).getByRole('button', { name: '重试' })).toBeEnabled()
  expect(within(stageActions).getByRole('button', { name: '重新匹配' })).toBeEnabled()
  assertNoBoundaryCrash(errorSpy)
})

it('真实详情页链路打开已采用接口清单时正常渲染清单表格、筛选栏与侧栏状态', async () => {
  const adoptedConfig = {
    schemaVersion: 'api_interface_config/1.0' as const,
    interfaceIds: ['if-create', 'if-notify'],
    items: [
      {
        interfaceId: 'if-create',
        name: '创建订单',
        method: 'POST',
        path: '/api/v1/orders',
        softwareRepositoryId: 'repo-order',
        softwareRepositoryName: 'order-service',
        source: 'automatic' as const,
        availability: 'available' as const,
        matchReason: '命中下单主流程',
        matchEvidence: {
          sourceBlockId: 'B1',
          locator: 'PRD §2.1',
          quote: '用户提交购物车后调用创建订单接口。',
        },
      },
      {
        interfaceId: 'if-notify',
        name: '发送结果通知',
        method: 'POST',
        path: '/api/v1/notifications',
        softwareRepositoryId: 'repo-notify',
        softwareRepositoryName: 'notify-service',
        source: 'manual' as const,
        availability: 'available' as const,
      },
    ],
  }
  const adoptedDetail = makeCandidate({
    candidateId: 'cand-adopted-53',
    createdAt: '2026-12-11T10:30:00Z',
    isCurrent: true,
    editable: false,
    interfaceConfig: adoptedConfig,
  })
  const { errorSpy } = mountDetailRoute({
    apiConfigured: true,
    current: {
      stage: 'interface_config',
      currentToken: 'tok-current-53',
      candidateId: 'cand-adopted-53',
      active: false,
      format: 'json',
      content: '{}',
      invalidatedAt: null,
      invalidatedReason: null,
      capabilities: { unifiedEnabled: true, matchEnabled: true },
      legacySourceState: 'none',
      interfaceConfig: adoptedConfig,
    },
    candidates: [makeSummary(adoptedDetail)],
    candidateDetails: { 'cand-adopted-53': adoptedDetail },
  })

  const user = userEvent.setup()
  await user.click(await screen.findByRole('button', { name: '选择API 测试分组' }))

  const dialog = await screen.findByRole('dialog', { name: '仓库画像 · 接口匹配' })
  const table = await within(dialog).findByRole('table', { name: '已捕获接口清单' })
  expect(within(table).getByText('创建订单')).toBeVisible()
  expect(within(table).getByText('发送结果通知')).toBeVisible()
  expect(within(dialog).getByRole('toolbar', { name: '接口清单筛选与操作' })).toBeVisible()

  const focusSummary = await screen.findByLabelText('内容概况')
  expect(focusSummary).toHaveTextContent('1 自动捕获')
  expect(focusSummary).toHaveTextContent('1 手动添加')
  expect(focusSummary).toHaveTextContent('2 个接口')

  const stageActions = await screen.findByLabelText('阶段操作')
  expect(within(stageActions).getByText('重新捕获并保存为新候选')).toBeVisible()
  expect(within(stageActions).getByRole('button', { name: '重新匹配' })).toBeEnabled()
  assertNoBoundaryCrash(errorSpy)
})
