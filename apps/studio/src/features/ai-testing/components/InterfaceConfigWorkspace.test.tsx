import { QueryClient, QueryClientProvider, focusManager } from '@tanstack/react-query'
import { useState } from 'react'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { MemoryRouter } from 'react-router-dom'
import { TestThemeProvider } from '@/test/TestThemeProvider'
import type {
  ConfigContinuation,
  InterfaceConfig,
  InterfaceConfigAttempt,
  InterfaceConfigCandidate,
  InterfaceConfigCurrent,
  InterfaceConfigItem,
} from '../api/interfaceConfig.api'
import { configCurrentKey, configDetailKey } from '../hooks/useInterfaceConfig'
import { usePersonalLlmChoice } from '../hooks/usePersonalLlmChoice'
import noGraphSnapshot from './__fixtures__/interface-config-no-graph.json'
import { InterfaceConfigWorkspace } from './InterfaceConfigWorkspace'

vi.mock('@/domain/projects/hooks/useProjectAccess', () => ({
  useProjectAccess: () => ({
    can: (action: string) =>
      action === 'write' ? allowWrite
        : action === 'execute' ? allowExecute
          : action === 'review' ? allowReview
            : true,
  }),
}))

const autoWithEvidence: InterfaceConfigItem = {
  interfaceId: 'if-create',
  name: '创建采集任务',
  method: 'POST',
  path: '/api/v2/dfmr/tasks',
  softwareRepositoryId: 'repo-sched',
  softwareRepositoryName: 'dfmr-scheduler-service',
  source: 'automatic',
  availability: 'available',
  matchReason: '命中「创建并初始化 DFMR 采集任务」动作与参数',
  matchEvidence: {
    sourceBlockId: 'B1',
    locator: 'DFMR-PRD.md §3.1 任务创建',
    quote: '运营或调度系统提交任务名称、设备分组与时间窗口，创建新的 DFMR 视频采集任务并返回 taskId。',
  },
}

const autoReasonOnly: InterfaceConfigItem = {
  interfaceId: 'if-list',
  name: '分页查询任务列表',
  method: 'GET',
  path: '/api/v2/dfmr/tasks',
  softwareRepositoryId: 'repo-sched',
  softwareRepositoryName: 'dfmr-scheduler-service',
  source: 'automatic',
  availability: 'available',
  matchReason: '命中「按状态分页查询任务」',
}

const manualItem: InterfaceConfigItem = {
  interfaceId: 'if-webhook',
  name: '推送心跳超时告警回调',
  method: 'POST',
  path: '/api/v2/dfmr/alerts/webhook',
  softwareRepositoryId: 'repo-ctrl',
  softwareRepositoryName: 'dfmr-control-engine',
  source: 'manual',
  availability: 'available',
}

const extraLibraryItem = {
  interfaceId: 'if-health',
  softwareRepositoryId: 'repo-ctrl',
  softwareRepositoryName: 'dfmr-control-engine',
  name: '查询边缘节点健康度',
  method: 'GET',
  path: '/api/v2/dfmr/nodes/health',
  description: '',
  tags: ['监控告警'],
  requirements: [],
  sourceType: 'manual',
}

const libraryItems = [
  {
    interfaceId: autoWithEvidence.interfaceId,
    softwareRepositoryId: 'repo-sched',
    softwareRepositoryName: 'dfmr-scheduler-service',
    name: autoWithEvidence.name!,
    method: autoWithEvidence.method!,
    path: autoWithEvidence.path!,
    description: '',
    tags: ['任务调度'],
    requirements: [],
    sourceType: 'manual',
  },
  {
    interfaceId: manualItem.interfaceId,
    softwareRepositoryId: 'repo-ctrl',
    softwareRepositoryName: 'dfmr-control-engine',
    name: manualItem.name!,
    method: manualItem.method!,
    path: manualItem.path!,
    description: '',
    tags: ['监控告警'],
    requirements: [],
    sourceType: 'manual',
  },
  extraLibraryItem,
]

function listing(items: InterfaceConfigItem[]): InterfaceConfig {
  return { schemaVersion: 'api_interface_config/1.0', items, interfaceIds: items.map(item => item.interfaceId) }
}

function savedReceipt(item: InterfaceConfigCandidate, replayed = false) {
  return {
    candidateId: item.candidateId,
    candidateToken: item.candidateToken,
    snapshotId: item.snapshotId,
    currentAttemptId: item.currentAttemptId,
    replayed,
  }
}

function makeCandidate(items = [autoWithEvidence], id = 'version-2'): InterfaceConfigCandidate {
  return {
    candidateId: id,
    snapshotId: `snapshot-${id}`,
    candidateToken: `token-${id}`,
    currentAttemptId: `attempt-${id}`,
    derivedFromCandidateId: null,
    disposition: 'available',
    generationMode: 'current',
    frozenAt: null,
    createdBy: 'user',
    createdAt: '2026-12-10T02:52:00Z',
    isCurrent: false,
    content: '{}',
    format: 'json',
    editable: true,
    interfaceConfig: listing(items),
  }
}

const catalogById = new Map<string, InterfaceConfigItem>([
  [autoWithEvidence.interfaceId, autoWithEvidence],
  [autoReasonOnly.interfaceId, autoReasonOnly],
  [manualItem.interfaceId, manualItem],
  [
    extraLibraryItem.interfaceId,
    {
      interfaceId: extraLibraryItem.interfaceId,
      name: extraLibraryItem.name,
      method: extraLibraryItem.method,
      path: extraLibraryItem.path,
      softwareRepositoryId: extraLibraryItem.softwareRepositoryId,
      softwareRepositoryName: extraLibraryItem.softwareRepositoryName,
      source: 'manual',
      availability: 'available',
    },
  ],
])

let slot: InterfaceConfigCurrent
let allowWrite: boolean
let allowExecute: boolean
let allowReview: boolean
let candidate: InterfaceConfigCandidate | null
let extraCandidate: InterfaceConfigCandidate | null
let adoptedCandidates: Map<string, InterfaceConfigCandidate>
let attempt: InterfaceConfigAttempt | null
let latestAttempt: InterfaceConfigAttempt | null | undefined
let continuation: ConfigContinuation | null
let failEdit: boolean
let failDerive: boolean
let failTransport: boolean
let legacyRunning: boolean
let runProducesEmpty: boolean
let adoptedDetailReply: (() => Promise<Response>) | undefined
let adoptedDeriveReply: (() => Promise<Response>) | undefined
let patchReply: ((body: Record<string, unknown>) => Promise<Response>) | undefined
let extractReply: ((body: Record<string, unknown>) => Response) | undefined
let currentReply: ((signal?: AbortSignal | null) => Promise<Response> | Response) | undefined
let candidateDetailReply: ((id: string) => Promise<Response> | Response) | undefined
let candidateRunReply: ((body: Record<string, unknown>) => Promise<Response> | Response) | undefined
let legacySourcesReply: ((page: number, pageSize: number) => Promise<Response> | Response) | undefined
let createReply: ((body: Record<string, unknown>) => Promise<Response> | Response) | undefined
let adoptReply: ((body: Record<string, unknown>) => Promise<Response> | Response) | undefined
let attemptReply: ((id: string) => Promise<Response> | Response) | undefined
let legacyMatchRunReply: ((pathname: string) => Promise<Response> | Response) | undefined
let llmConnections: { connectionId: string; name: string; status: 'active' | 'disabled'; modelId?: string }[]
let calls: { path: string; method: string; body: Record<string, unknown> }[]

const onOpenExtraction = vi.fn()
const chooseConnection = vi.fn(async () => 'model')
const prefix = '/v1/requirements/req/generation/api/stages/interface_config'
const extractRun = '/v1/requirements/req/generation/api/stages/interface_extract/candidate-run'
const ok = (data: unknown, status = 200) =>
  new Response(JSON.stringify({ code: status >= 400 ? status : 0, message: 'test', data }), { status })

beforeEach(() => {
  allowWrite = true
  allowExecute = true
  allowReview = true
  adoptedDetailReply = undefined
  adoptedDeriveReply = undefined
  patchReply = undefined
  extractReply = undefined
  currentReply = undefined
  candidateDetailReply = undefined
  candidateRunReply = undefined
  legacySourcesReply = undefined
  createReply = undefined
  adoptReply = undefined
  attemptReply = undefined
  legacyMatchRunReply = undefined
  slot = {
    stage: 'interface_config',
    currentToken: 'slot-token',
    candidateId: null,
    content: null,
    format: null,
    invalidatedAt: null,
    invalidatedReason: null,
    active: false,
    capabilities: { unifiedEnabled: true, matchEnabled: true },
  }
  adoptedCandidates = new Map()
  candidate = null
  extraCandidate = null
  attempt = null
  latestAttempt = undefined
  continuation = null
  failEdit = false
  failDerive = false
  failTransport = false
  legacyRunning = false
  runProducesEmpty = false
  llmConnections = [
    { connectionId: 'llm-a', name: '本人模型 A', status: 'active', modelId: 'gpt-5-mini' },
    { connectionId: 'llm-b', name: '本人模型 B', status: 'active', modelId: 'claude-sonnet' },
  ]
  calls = []

  vi.stubGlobal('fetch', vi.fn(async (input: string, init: RequestInit = {}) => {
    const method = init.method ?? 'GET'
    const url = new URL(input, 'http://localhost')
    const pathname = url.pathname
    const body = init.body ? JSON.parse(String(init.body)) as Record<string, unknown> : {}
    const relPath = pathname.startsWith(prefix) ? pathname.slice(prefix.length) : pathname
    calls.push({ path: relPath, body, method })

    if (pathname === '/v1/requirements/req/software-repositories') {
      return ok({
        items: [
          {
            requirementId: 'req',
            softwareRepositoryId: 'repo-sched',
            softwareRepositoryName: 'dfmr-scheduler-service',
            basePath: '',
            repository: null,
            branch: 'main',
            baselineBranch: 'main',
          },
          {
            requirementId: 'req',
            softwareRepositoryId: 'repo-ctrl',
            softwareRepositoryName: 'dfmr-control-engine',
            basePath: '',
            repository: null,
            branch: 'main',
            baselineBranch: 'main',
          },
        ],
        total: 2,
      })
    }
    if (pathname.startsWith('/v1/software-repositories/')) {
      const repoId = pathname.split('/')[3]
      const rows = libraryItems.filter(item => item.softwareRepositoryId === repoId)
      return ok({ items: rows, total: rows.length })
    }
    if (pathname === '/v1/projects/project/api-interfaces') {
      return ok({ items: libraryItems, total: libraryItems.length })
    }
    if (pathname === '/v1/projects/project/integrations/llm/connections') {
      return ok({ items: llmConnections, total: llmConnections.length })
    }
    if (pathname === extractRun && extractReply) return extractReply(body)
    if (pathname.startsWith('/v1/requirements/req/generation/api/interface-match/runs/') && legacyMatchRunReply) {
      return legacyMatchRunReply(pathname)
    }
    if (relPath === '/current') return currentReply ? currentReply(init.signal) : ok(slot)
    if (relPath === '/legacy-sources') {
      const page = Number(url.searchParams.get('page') ?? 1)
      const pageSize = Number(url.searchParams.get('pageSize') ?? 20)
      return legacySourcesReply ? legacySourcesReply(page, pageSize) : ok({ items: [], total: 0, page, pageSize })
    }
    if (relPath === '/continuation') return ok({ continuation })
    if (relPath === '/candidates' && method === 'GET') {
      const items = [candidate, extraCandidate].filter((item): item is InterfaceConfigCandidate => Boolean(item))
      return ok({ items: items.map(item => ({ ...item, interfaceCount: item.interfaceConfig.items.length })), total: items.length, page: 1, pageSize: 20 })
    }
    if (relPath === '/attempts/latest') return ok({ attempt: latestAttempt === undefined ? attempt : latestAttempt })
    if (relPath.startsWith('/attempts/')) {
      const attemptId = decodeURIComponent(relPath.slice('/attempts/'.length))
      return attemptReply ? attemptReply(attemptId) : ok({ attempt })
    }
    if (relPath === '/candidate-run') {
      if (candidateRunReply) return candidateRunReply(body)
      if (failTransport) { failTransport = false; throw new TypeError('fetch failed') }
      if (legacyRunning) return ok({ reason: 'stage_active', legacyMatchRunId: 'legacy-run' }, 409)
      candidate = { ...makeCandidate(runProducesEmpty ? [] : [autoWithEvidence]), emptyFromCapture: runProducesEmpty }
      attempt = { attemptId: 'run-2', status: 'succeeded', candidateId: candidate.candidateId }
      return ok({ requestId: body.requestId, attemptId: 'run-2', status: 'queued', replayed: false }, 202)
    }
    if (relPath === '/candidates/version-2' && method === 'PATCH') {
      if (patchReply) return patchReply(body)
      if (failEdit) {
        failEdit = false
        candidate = { ...(candidate ?? makeCandidate()), candidateToken: 'new-token' }
        return ok({ reason: 'concurrent_change' }, 409)
      }
      const removed = new Set((body.removeInterfaceIds as string[] | undefined) ?? [])
      let items = (candidate?.interfaceConfig.items ?? [autoWithEvidence]).filter(item => !removed.has(item.interfaceId))
      for (const id of (body.addInterfaceIds as string[] | undefined) ?? []) {
        if (!items.some(item => item.interfaceId === id)) {
          const found = catalogById.get(id) ?? { interfaceId: id, name: id, method: 'GET', path: `/${id}`, source: 'manual' as const, availability: 'available' as const }
          items = [...items, { ...found, source: 'manual' }]
        }
      }
      candidate = {
        ...(candidate ?? makeCandidate(items)),
        candidateToken: `edited-${calls.length}`,
        currentAttemptId: `attempt-edited-${calls.length}`,
        emptyFromCapture: false,
        interfaceConfig: listing(items),
      }
      return ok(savedReceipt(candidate))
    }
    if (relPath === '/candidates/version-2' && method === 'GET') return candidateDetailReply ? candidateDetailReply('version-2') : ok(candidate)
    if (relPath === '/candidates/candidate-b' && method === 'GET') return ok(extraCandidate)
    if (relPath === '/candidates/adopted-v1/derive' && method === 'POST' && adoptedDeriveReply) return adoptedDeriveReply()
    const maybeId = relPath.split('/')[2]
    const adoptedItem = adoptedCandidates.get(maybeId)
    if (adoptedItem && method === 'GET') return ok(adoptedItem)
    if (adoptedItem && relPath.endsWith('/derive') && method === 'POST') {
      const removed = new Set((body.removeInterfaceIds as string[] | undefined) ?? [])
      const nextItems = adoptedItem.interfaceConfig.items.filter(item => !removed.has(item.interfaceId))
      for (const id of (body.addInterfaceIds as string[] | undefined) ?? []) {
        if (!nextItems.some(item => item.interfaceId === id)) {
          const found = catalogById.get(id)
          if (found) nextItems.push({ ...found, source: 'manual' })
        }
      }
      candidate = makeCandidate(nextItems)
      return ok({ candidateId: candidate.candidateId })
    }
    if (relPath === '/candidates/adopted-v1' && method === 'GET') {
      return adoptedDetailReply?.() ?? ok({
        ...makeCandidate([autoWithEvidence]),
        candidateId: 'adopted-v1',
        editable: false,
        frozenAt: '2026-12-09T00:00:00Z',
      })
    }
    if (relPath === '/candidates/adopted-v1/derive' && method === 'POST') {
      if (failDerive) { failDerive = false; return ok({ reason: 'concurrent_change' }, 409) }
      const baseItems = slot.interfaceConfig?.items ?? [autoWithEvidence]
      const removed = new Set((body.removeInterfaceIds as string[] | undefined) ?? [])
      const nextItems = baseItems.filter(item => !removed.has(item.interfaceId))
      for (const id of (body.addInterfaceIds as string[] | undefined) ?? []) {
        if (!nextItems.some(item => item.interfaceId === id)) {
          const found = catalogById.get(id)
          if (found) nextItems.push({ ...found, source: 'manual' })
        }
      }
      candidate = makeCandidate(nextItems)
      return ok({ candidateId: candidate.candidateId })
    }
    if (relPath === '/candidates' && method === 'POST') {
      if (createReply) return createReply(body)
      const baseItems = body.interfaceIds ? [] : (slot.legacySeed?.interfaceConfig.items ?? [])
      const nextItems = [...baseItems]
      for (const id of (body.addInterfaceIds as string[] | undefined) ?? []) {
        if (!nextItems.some(item => item.interfaceId === id)) {
          const found = catalogById.get(id)
          if (found) nextItems.push({ ...found, source: 'manual' })
        }
      }
      candidate = makeCandidate(nextItems)
      return ok(savedReceipt(candidate), 201)
    }
    if (relPath === '/adoption/check') return ok({ canAdopt: true, blockingSources: [] })
    if (relPath === '/adoption') {
      if (adoptReply) return adoptReply(body)
      slot = { ...slot, candidateId: 'version-2', currentToken: 'adopted', interfaceConfig: candidate?.interfaceConfig }
      if (body.continueAfter) {
        continuation = { candidateId: 'version-2', snapshotId: 'snapshot-version-2', contentToken: 'adopted', attemptId: 'extract-attempt' }
      }
      return ok({
        requestId: body.requestId,
        candidateId: 'version-2',
        contentToken: 'adopted',
        replayed: false,
        continuationAttemptId: body.continueAfter ? 'extract-attempt' : null,
      })
    }
    throw new Error(`Unexpected request ${method} ${input}`)
  }))
})

afterEach(() => {
  cleanup()
  focusManager.setFocused(undefined)
  vi.unstubAllGlobals()
  vi.clearAllMocks()
})

function mount(client = new QueryClient({ defaultOptions: { queries: { retry: false } } })) {
  const body = document.createElement('div')
  const footer = document.createElement('div')
  document.body.append(body, footer)
  const result = render(
    <TestThemeProvider>
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <InterfaceConfigWorkspace
            open
            projectId="project"
            requirementId="req"
            actorId="actor"
            onClose={() => undefined}
            chooseConnection={chooseConnection}
            onOpenExtraction={onOpenExtraction}
            inspectorContainer={body}
            inspectorActionContainer={footer}
          />
        </MemoryRouter>
      </QueryClientProvider>
    </TestThemeProvider>,
  )
  return { client, close: () => { result.unmount(); body.remove(); footer.remove() } }
}

const writes = (path: string) => calls.filter(call => call.path === path && call.method !== 'GET')

it('renders pure captured interface list with filters, expandable verbatim evidence, and no graph/scenario chrome', async () => {
  candidate = makeCandidate([autoWithEvidence, autoReasonOnly, manualItem])
  const { close } = mount()
  fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))

  expect(await screen.findByRole('table', { name: '已捕获接口清单' })).toBeVisible()
  expect(screen.queryByLabelText('捕获接口统计')).not.toBeInTheDocument()
  expect(screen.queryByText(/自动捕获 \d+ 个关联接口/)).not.toBeInTheDocument()
  const toolbar = screen.getByRole('toolbar', { name: '接口清单筛选与操作' })
  expect(within(toolbar).getByRole('button', { name: '全部 3' })).toBeVisible()
  expect(within(toolbar).getByRole('button', { name: '自动捕获 2' })).toBeVisible()
  expect(within(toolbar).getByRole('button', { name: '手动添加 1' })).toBeVisible()
  expect(within(toolbar).getByLabelText('搜索接口')).toBeVisible()
  expect(within(toolbar).getByLabelText('HTTP Method 筛选')).toBeVisible()
  expect(within(toolbar).getByLabelText('所属仓库筛选')).toBeVisible()
  expect(within(toolbar).getByRole('button', { name: '刷新' })).toBeEnabled()
  expect(within(toolbar).getByRole('button', { name: /从接口库手动添加/ })).toBeEnabled()
  expect(screen.queryByRole('region', { name: '接口依赖图' })).not.toBeInTheDocument()
  expect(screen.queryByText(/生成前检查|未覆盖原因|动作覆盖率/)).not.toBeInTheDocument()

  // Click matchReason with matchEvidence to expand verbatim locator + quote
  const reasonBtn = screen.getByRole('button', { name: /命中「创建并初始化 DFMR 采集任务」动作与参数/ })
  expect(reasonBtn).toHaveAttribute('aria-expanded', 'false')
  fireEvent.click(reasonBtn)
  expect(reasonBtn).toHaveAttribute('aria-expanded', 'true')
  expect(screen.getByText('DFMR-PRD.md §3.1 任务创建')).toBeVisible()
  expect(screen.getByText(autoWithEvidence.matchEvidence!.quote)).toBeVisible()

  // Row with matchReason only (no matchEvidence) renders plain text without expand button
  expect(screen.getByText('命中「按状态分页查询任务」')).toBeVisible()
  expect(screen.queryByRole('button', { name: /命中「按状态分页查询任务」/ })).not.toBeInTheDocument()

  // Filter by source chip
  fireEvent.click(screen.getByRole('button', { name: '手动添加 1' }))
  expect(screen.getByText('推送心跳超时告警回调')).toBeVisible()
  expect(screen.queryByText('创建采集任务')).not.toBeInTheDocument()

  // Search filter + clear filters
  fireEvent.change(screen.getByLabelText('搜索接口'), { target: { value: '不存在关键词' } })
  expect(screen.getByText('没有符合当前筛选条件的接口。')).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: '清空筛选' }))
  expect(screen.getByText('创建采集任务')).toBeVisible()
  close()
})

it('prevents duplicate additions and immediately writes multi-selected library interfaces', async () => {
  candidate = makeCandidate([autoWithEvidence])
  const { close } = mount()
  fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))
  await screen.findByText('创建采集任务')

  fireEvent.click(screen.getByRole('button', { name: /从接口库手动添加/ }))
  const dialog = (await screen.findByText('从项目接口库手动添加')).closest('.ant-modal') as HTMLElement

  // Already-selected interface is checked & disabled with 已在清单 tag
  const existingCheckbox = await within(dialog).findByRole('checkbox', { name: '选择接口 创建采集任务' })
  expect(existingCheckbox).toBeChecked()
  expect(existingCheckbox).toBeDisabled()
  expect(within(dialog).getByText('已在清单')).toBeInTheDocument()

  // Multi-select two new interfaces
  fireEvent.click(within(dialog).getByRole('checkbox', { name: '选择接口 推送心跳超时告警回调' }))
  fireEvent.click(within(dialog).getByRole('checkbox', { name: '选择接口 查询边缘节点健康度' }))
  fireEvent.click(within(dialog).getByRole('button', { name: /加入接口清单（2）/ }))

  await waitFor(() => expect(writes('/candidates/version-2')).toHaveLength(1))
  expect(writes('/candidates/version-2')[0].body).toMatchObject({
    expectedCandidateToken: 'token-version-2',
    expectedAttemptId: 'attempt-version-2',
    addInterfaceIds: ['if-webhook', 'if-health'],
  })
  expect(await screen.findByText('已手动添加 2 个接口（即时写入）')).toBeVisible()
  expect(await screen.findByText('查询边缘节点健康度')).toBeVisible()
  close()
})

it('removes a manual interface on a pure-capture candidate with confirmation and supports version-locked undo', async () => {
  candidate = makeCandidate([autoWithEvidence, manualItem])
  const { close } = mount()
  fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))
  await screen.findByText('推送心跳超时告警回调')

  fireEvent.click(screen.getByRole('button', { name: '移出接口 推送心跳超时告警回调' }))
  const dialog = (await screen.findByText('移出当前接口配置？')).closest('.ant-modal') as HTMLElement
  expect(within(dialog).getByText(/移出后将即时更新当前候选清单/)).toBeInTheDocument()
  fireEvent.click(within(dialog).getByRole('button', { name: '确认移出' }))

  await waitFor(() => expect(writes('/candidates/version-2')).toHaveLength(1))
  expect(writes('/candidates/version-2')[0].body).toMatchObject({ removeInterfaceIds: ['if-webhook'] })
  expect(await screen.findByText('已将「推送心跳超时告警回调」移出配置（即时写入）')).toBeVisible()
  expect(screen.queryByRole('button', { name: '移出接口 推送心跳超时告警回调' })).not.toBeInTheDocument()

  // Lossless undo immediately writes back addInterfaceIds with pinned post-removal candidateToken
  const postRemovalToken = candidate.candidateToken
  await waitFor(() => expect(screen.getByRole('button', { name: '撤销移出' })).toBeEnabled())
  fireEvent.click(screen.getByRole('button', { name: '撤销移出' }))
  await waitFor(() => expect(writes('/candidates/version-2')).toHaveLength(2))
  expect(writes('/candidates/version-2')[1].body).toMatchObject({
    addInterfaceIds: ['if-webhook'],
    expectedCandidateToken: postRemovalToken,
  })
  expect(await screen.findByText('已撤销移出「推送心跳超时告警回调」，手动接口已恢复至当前清单。')).toBeVisible()
  expect(screen.getByText('已恢复')).toBeVisible()
  close()
})

it('handles zero-hit succeeded capture candidate by disabling adopt until user manually adds an interface', async () => {
  runProducesEmpty = true
  const { close } = mount()
  const actions = screen.getByRole('region', { name: '阶段操作' })
  fireEvent.click(await within(actions).findByRole('button', { name: '重新匹配' }))

  expect(await screen.findByText('本次自动捕获未命中关联接口（0 命中）')).toBeVisible()
  const adoptBtn = screen.getByRole('button', { name: /采用并生成接口用例/ })
  expect(adoptBtn).toBeDisabled()

  // Manually add one interface from library -> adopt becomes enabled
  fireEvent.click(screen.getAllByRole('button', { name: /从接口库手动添加/ })[0])
  const dialog = (await screen.findByText('从项目接口库手动添加')).closest('.ant-modal') as HTMLElement
  fireEvent.click(await within(dialog).findByRole('checkbox', { name: '选择接口 查询边缘节点健康度' }))
  fireEvent.click(within(dialog).getByRole('button', { name: /加入接口清单（1）/ }))

  const table = await screen.findByRole('table', { name: '已捕获接口清单' })
  expect(within(table).getByText('查询边缘节点健康度')).toBeVisible()
  await waitFor(() => expect(screen.getByRole('button', { name: /采用并生成接口用例/ })).toBeEnabled())

  // Adopt and continue directly triggers continuation extraction
  fireEvent.click(screen.getByRole('button', { name: /采用并生成接口用例/ }))
  await waitFor(() => expect(onOpenExtraction).toHaveBeenCalledWith({
    attemptId: 'extract-attempt',
    confirmationId: null,
    configCandidateId: 'version-2',
    configSnapshotId: 'snapshot-version-2',
    currentToken: 'adopted',
  }))
  expect(writes('/adoption')[0].body).toMatchObject({ continueAfter: true, expectedCurrentToken: 'slot-token', connectionId: 'model' })
  close()
})

it('supports adopt-only from split button dropdown and blocks adopt when any interface is unavailable', async () => {
  candidate = makeCandidate([
    autoWithEvidence,
    { interfaceId: 'if-gone', name: '', method: '', path: '', source: 'automatic', availability: 'unavailable' },
  ])
  const { close } = mount()
  fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))
  expect(await screen.findByText('已不可用')).toBeVisible()
  expect(screen.getByRole('button', { name: /采用并生成接口用例/ })).toBeDisabled()

  // Remove the unavailable interface -> adopt becomes enabled -> choose 仅采用当前配置
  fireEvent.click(screen.getByRole('button', { name: '移出接口 不可用接口' }))
  const dialog = (await screen.findByText('移出当前接口配置？')).closest('.ant-modal') as HTMLElement
  fireEvent.click(within(dialog).getByRole('button', { name: '确认移出' }))
  await waitFor(() => expect(screen.getByRole('button', { name: /采用并生成接口用例/ })).toBeEnabled())

  fireEvent.click(screen.getByRole('button', { name: '更多采用选项' }))
  fireEvent.click(await screen.findByRole('menuitem', { name: '仅采用当前配置' }))
  await waitFor(() => expect(writes('/adoption')).toHaveLength(1))
  expect(writes('/adoption')[0].body).not.toHaveProperty('continueAfter')
  expect(onOpenExtraction).not.toHaveBeenCalled()
  close()
})

it('shows real observed running attempt log without fake batch logs and allows inspecting existing list', async () => {
  slot = { ...slot, candidateId: 'adopted-v1', interfaceConfig: listing([autoWithEvidence]) }
  latestAttempt = { attemptId: 'active-run-1234', status: 'running' }
  const { close } = mount()

  expect(await screen.findByText('正在从关联接口库捕获需求接口…')).toBeVisible()
  const log = screen.getByRole('log')
  expect(log).toHaveTextContent(/active-r/)
  expect(log).not.toHaveTextContent(/批次 1\/3/)
  expect(screen.getByText(/完成后可在右侧阶段栏查看新候选/)).toBeVisible()
  expect(screen.queryByText(/将自动打开新候选/)).not.toBeInTheDocument()
  expect(screen.getByRole('status', { name: '正在生成新候选' })).toBeVisible()

  // Can inspect existing list while running, then return to capture progress
  fireEvent.click(screen.getByRole('button', { name: '查看已有清单（1）' }))
  expect(await screen.findByText('创建采集任务')).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: '查看捕获进度' }))
  expect(await screen.findByText('正在从关联接口库捕获需求接口…')).toBeVisible()
  close()
})

it('reopens failed capture attempt with one-click retry and replays unconfirmed transport command', async () => {
  attempt = { attemptId: 'failed-1', status: 'failed', errorMessage: '模型服务响应超时' }
  failTransport = true
  const first = mount()

  expect(await screen.findByText('自动捕获接口未完成')).toBeVisible()
  expect(screen.getAllByText('模型服务响应超时').length).toBeGreaterThan(0)
  fireEvent.click(screen.getByRole('button', { name: /一键重试匹配/ }))

  await screen.findByText('上次请求的结果尚未确认')
  const original = writes('/candidate-run')[0].body
  expect(original).toMatchObject({ retryAttemptId: 'failed-1', connectionId: 'model' })
  first.close()

  const second = mount(first.client)
  fireEvent.click(screen.getByRole('button', { name: '重试上次请求' }))
  expect(await screen.findByText('创建采集任务')).toBeVisible()
  expect(writes('/candidate-run')[1].body).toEqual(original)
  closeAndClean(second)
})

function closeAndClean(mounted: { close: () => void }) {
  mounted.close()
}

it('shows scope/manual-supplement warnings for partial_catalog and direct_reference_unresolved on succeeded capture', async () => {
  slot = { ...slot, candidateId: 'adopted-v1', interfaceConfig: listing([autoWithEvidence]) }
  attempt = {
    attemptId: 'run-warn',
    status: 'succeeded',
    candidateId: 'adopted-v1',
    warnings: ['partial_catalog', 'direct_reference_unresolved'],
  }
  const { close } = mount()
  expect(await screen.findByText(/部分关联仓库的接口目录未完整查询/)).toBeVisible()
  expect(screen.getByText(/需求中部分接口引用未能自动唯一确认/)).toBeVisible()
  close()
})

it('renders both historical no-graph 20-item snapshots and legacy graph/matchReport snapshots cleanly as interface lists', async () => {
  slot = {
    ...slot,
    candidateId: noGraphSnapshot.candidateId,
    interfaceConfig: noGraphSnapshot.interfaceConfig as InterfaceConfig,
  }
  extraCandidate = {
    ...makeCandidate([autoWithEvidence, manualItem], 'candidate-b'),
    interfaceConfig: {
      ...listing([autoWithEvidence, manualItem]),
      graph: { schemaVersion: 'api_dependency_graph/1.0', scenarios: [{ scenarioId: 'legacy-s', title: '旧场景', steps: [] }] },
      validation: { scenarios: [{ scenarioId: 'legacy-s', status: 'incomplete', gaps: [{ code: 'legacy_gap', detail: '旧缺口' }] }] },
      matchReport: { actions: [{ actionId: 'a1', verb: '创建', object: '订单', coverage: [] }] },
    },
  }
  const { close } = mount()

  expect(await screen.findByText('示例接口 01')).toBeVisible()
  expect(screen.getByText('示例接口 20')).toBeVisible()
  expect(screen.queryByText('该版本没有依赖图')).not.toBeInTheDocument()

  // Switch to historical candidate carrying legacy graph/validation/matchReport
  fireEvent.click(screen.getByRole('button', { name: /候选 candidat/ }))
  expect(await screen.findByText('创建采集任务')).toBeVisible()
  expect(screen.queryByText('旧场景')).not.toBeInTheDocument()
  expect(screen.queryByText('旧缺口')).not.toBeInTheDocument()
  expect(screen.queryByText(/查看匹配明细|生成前检查/)).not.toBeInTheDocument()
  close()
})

it('derives a new candidate when removing from the current adopted version and handles 409/408 guards', async () => {
  const adopted = { ...makeCandidate([autoWithEvidence, manualItem], 'adopted-v1'), editable: false }
  slot = { ...slot, candidateId: 'adopted-v1', interfaceConfig: adopted.interfaceConfig }
  adoptedCandidates.set('adopted-v1', adopted)
  adoptedDeriveReply = async () => ok({ reason: 'timeout' }, 408)
  const { close } = mount()

  await screen.findByText('推送心跳超时告警回调')
  fireEvent.click(screen.getByRole('button', { name: '移出接口 推送心跳超时告警回调' }))
  const dialog = (await screen.findByText('移出当前接口配置？')).closest('.ant-modal') as HTMLElement
  expect(within(dialog).getByText(/移出后将自动派生新候选/)).toBeInTheDocument()
  fireEvent.click(within(dialog).getByRole('button', { name: '确认移出' }))

  // Uncertain 408 prompts exact replay
  const replayBtn = await within(dialog).findByRole('button', { name: '重试上次请求' })
  adoptedDeriveReply = undefined
  fireEvent.click(replayBtn)
  await waitFor(() => expect(writes('/candidates/adopted-v1/derive')).toHaveLength(2))
  expect(writes('/candidates/adopted-v1/derive')[1].body).toEqual(writes('/candidates/adopted-v1/derive')[0].body)
  await waitFor(() => expect(screen.queryByText('移出当前接口配置？')).not.toBeInTheDocument())
  close()
})

it('requires fresh review when current adoption changes while removal dialog is open', async () => {
  const old = { ...makeCandidate([autoWithEvidence], 'adopted-v1'), candidateToken: 'a-token', editable: false }
  const next = { ...makeCandidate([autoWithEvidence], 'candidate-b'), candidateToken: 'b-token', editable: false }
  slot = { ...slot, candidateId: old.candidateId, interfaceConfig: old.interfaceConfig }
  adoptedCandidates.set(old.candidateId, old)
  extraCandidate = next
  const { client, close } = mount()

  fireEvent.click(await screen.findByRole('button', { name: '移出接口 创建采集任务' }))
  const dialog = (await screen.findByText('移出当前接口配置？')).closest('.ant-modal') as HTMLElement
  const originalConfirm = within(dialog).getByRole('button', { name: '确认移出' })

  slot = { ...slot, candidateId: next.candidateId, currentToken: 'adoption-b', interfaceConfig: next.interfaceConfig }
  act(() => {
    client.setQueryData(configCurrentKey('req'), slot)
    client.setQueryData(configDetailKey('req', next.candidateId), next)
    fireEvent.click(originalConfirm)
  })
  expect(writes('/candidates/candidate-b/derive')).toHaveLength(0)
  expect(await within(dialog).findByText('配置版本已变化，请重新核对后确认。')).toBeInTheDocument()
  fireEvent.click(within(dialog).getByRole('button', { name: '重新确认移出' }))
  await waitFor(() => expect(writes('/candidates/candidate-b/derive')[0]?.body).toMatchObject({
    expectedCandidateToken: 'b-token',
    removeInterfaceIds: ['if-create'],
  }))
  close()
})

it('recovers unqueued continuation extraction and handles legacy running stage_active', async () => {
  slot = {
    ...slot,
    candidateId: 'config-a',
    currentToken: 'token-a',
    interfaceConfig: listing([manualItem]),
    capabilities: { unifiedEnabled: false, matchEnabled: false },
  }
  continuation = {
    candidateId: 'config-a',
    snapshotId: 'snapshot-a',
    contentToken: 'token-a',
    attemptId: null,
    errorCode: 'continuation_not_queued',
  }
  extractReply = body => {
    continuation = { ...continuation!, attemptId: 'extract-a2', errorCode: '' }
    return ok({ requestId: body.requestId, attemptId: 'extract-a2', replayed: false })
  }
  const { close } = mount()
  expect(await screen.findByText('推送心跳超时告警回调')).toBeVisible()
  expect(screen.queryByRole('button', { name: /从接口库手动添加/ })).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: /移出接口/ })).not.toBeInTheDocument()

  fireEvent.click(await screen.findByRole('button', { name: '重试提取' }))
  await waitFor(() => expect(onOpenExtraction).toHaveBeenCalledWith({
    attemptId: 'extract-a2',
    confirmationId: null,
    configCandidateId: 'config-a',
    configSnapshotId: 'snapshot-a',
    currentToken: 'token-a',
  }))
  close()
})

it('shows wait message for active legacy match and hides mutation buttons for read-only accounts', async () => {
  legacyRunning = true
  const first = mount()
  const actions = screen.getByRole('region', { name: '阶段操作' })
  fireEvent.click(await within(actions).findByRole('button', { name: '重新匹配' }))
  expect(await screen.findByText('已有匹配在运行，等待本次运行完成即可。')).toBeVisible()
  first.close()

  allowWrite = false
  allowExecute = false
  allowReview = false
  slot = { ...slot, candidateId: 'adopted-v1', interfaceConfig: listing([autoWithEvidence]) }
  const second = mount()
  expect(await screen.findByText('创建采集任务')).toBeVisible()
  expect(screen.queryByRole('button', { name: /从接口库手动添加/ })).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: /移出接口/ })).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: '重新匹配' })).not.toBeInTheDocument()
  second.close()
})

it('locks the opened candidate/version in the picker modal and blocks writes after external refresh or candidate switch', async () => {
  candidate = makeCandidate([autoWithEvidence], 'version-2')
  extraCandidate = makeCandidate([manualItem], 'candidate-b')
  const { client, close } = mount()
  fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))
  await screen.findByText('创建采集任务')

  fireEvent.click(screen.getByRole('button', { name: /从接口库手动添加/ }))
  const dialog = (await screen.findByText('从项目接口库手动添加')).closest('.ant-modal') as HTMLElement
  fireEvent.click(await within(dialog).findByRole('checkbox', { name: '选择接口 查询边缘节点健康度' }))

  // External refresh advances version-2 candidateToken while picker is open
  candidate = { ...candidate, candidateToken: 'token-refreshed' }
  act(() => { client.setQueryData(configDetailKey('req', 'version-2'), candidate) })

  expect(await within(dialog).findByText('当前候选或配置版本已变化')).toBeInTheDocument()
  expect(within(dialog).getByRole('button', { name: /加入接口清单（1）/ })).toBeDisabled()
  expect(writes('/candidates/version-2')).toHaveLength(0)

  // Closing picker and switching to candidate-b never writes stale selection
  fireEvent.click(within(dialog).getByRole('button', { name: /取\s*消/ }))
  fireEvent.click(screen.getByRole('button', { name: /候选 candidat/ }))
  await screen.findByText('推送心跳超时告警回调')
  expect(writes('/candidates/version-2')).toHaveLength(0)
  expect(writes('/candidates/candidate-b')).toHaveLength(0)

  // Open picker on current adopted version; changing adopted source also locks submission
  const adopted = { ...makeCandidate([autoWithEvidence], 'adopted-v1'), editable: false }
  slot = { ...slot, candidateId: 'adopted-v1', currentToken: 'adopt-1', interfaceConfig: adopted.interfaceConfig }
  adoptedCandidates.set('adopted-v1', adopted)
  act(() => {
    client.setQueryData(configCurrentKey('req'), slot)
    client.setQueryData(configDetailKey('req', 'adopted-v1'), adopted)
  })
  fireEvent.click(screen.getByRole('button', { name: '查看当前内容' }))
  await screen.findByText('创建采集任务')
  fireEvent.click(screen.getByRole('button', { name: /从接口库手动添加/ }))
  const adoptedDialog = (await screen.findByText('从项目接口库手动添加')).closest('.ant-modal') as HTMLElement
  fireEvent.click(await within(adoptedDialog).findByRole('checkbox', { name: '选择接口 查询边缘节点健康度' }))
  slot = { ...slot, candidateId: 'candidate-b', currentToken: 'adopt-2', interfaceConfig: extraCandidate.interfaceConfig }
  act(() => { client.setQueryData(configCurrentKey('req'), slot) })
  expect(await within(adoptedDialog).findByText('当前候选或配置版本已变化')).toBeInTheDocument()
  expect(within(adoptedDialog).getByRole('button', { name: /加入接口清单（1）/ })).toBeDisabled()
  expect(writes('/candidates/adopted-v1/derive')).toHaveLength(0)
  expect(writes('/candidates/candidate-b/derive')).toHaveLength(0)
  close()
})

it('replays an uncertain manual-add command with exact payload and clears checked selections when reopening on another candidate', async () => {
  candidate = makeCandidate([autoWithEvidence], 'version-2')
  extraCandidate = makeCandidate([manualItem], 'candidate-b')
  patchReply = async () => ok({ reason: 'timeout' }, 408)
  const { close } = mount()
  fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))
  await screen.findByText('创建采集任务')

  fireEvent.click(screen.getByRole('button', { name: /从接口库手动添加/ }))
  const dialog = (await screen.findByText('从项目接口库手动添加')).closest('.ant-modal') as HTMLElement
  fireEvent.click(await within(dialog).findByRole('checkbox', { name: '选择接口 查询边缘节点健康度' }))
  fireEvent.click(within(dialog).getByRole('button', { name: /加入接口清单（1）/ }))

  const replayBtn = await within(dialog).findByRole('button', { name: '重试上次请求' })
  expect(within(dialog).getByRole('button', { name: /加入接口清单/ })).toBeDisabled()
  expect(within(dialog).getByRole('checkbox', { name: '选择接口 查询边缘节点健康度' })).toBeDisabled()
  const firstBody = writes('/candidates/version-2')[0].body

  patchReply = undefined
  fireEvent.click(replayBtn)
  await waitFor(() => expect(writes('/candidates/version-2')).toHaveLength(2))
  expect(writes('/candidates/version-2')[1].body).toEqual(firstBody)
  expect(await screen.findByText('已手动添加 1 个接口（即时写入）')).toBeVisible()
  expect(await screen.findByText('查询边缘节点健康度')).toBeVisible()

  // Switch to candidate-b and reopen picker: stale checked selection from replay must NOT carry over
  fireEvent.click(screen.getByRole('button', { name: /候选 candidat/ }))
  await screen.findByText('推送心跳超时告警回调')
  fireEvent.click(screen.getByRole('button', { name: /从接口库手动添加/ }))
  const nextDialog = (await screen.findByText('从项目接口库手动添加')).closest('.ant-modal') as HTMLElement
  const healthCheckbox = await within(nextDialog).findByRole('checkbox', { name: '选择接口 查询边缘节点健康度' })
  expect(healthCheckbox).not.toBeChecked()
  expect(within(nextDialog).getByRole('button', { name: /加入接口清单（0）/ })).toBeDisabled()
  close()
})

it('warns on lossy automatic or legacy-graph removal and never offers a misleading undo or rematch label', async () => {
  candidate = {
    ...makeCandidate([autoWithEvidence, manualItem], 'version-2'),
    interfaceConfig: {
      ...listing([autoWithEvidence, manualItem]),
      graph: { schemaVersion: 'api_dependency_graph/1.0', scenarios: [{ scenarioId: 's1', title: 'S1', steps: [] }] },
    },
  }
  const { close } = mount()
  fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))
  await screen.findByText('创建采集任务')

  fireEvent.click(screen.getByRole('button', { name: '移出接口 创建采集任务' }))
  const dialog = (await screen.findByText('移出当前接口配置？')).closest('.ant-modal') as HTMLElement
  expect(within(dialog).getByText(/无法直接恢复自动来源、命中理由与原文引文/)).toBeInTheDocument()
  expect(within(dialog).getByText(/同步清理该接口关联的旧步骤与连线/)).toBeInTheDocument()
  expect(within(dialog).queryByText(/重新匹配/)).not.toBeInTheDocument()
  fireEvent.click(within(dialog).getByRole('button', { name: '确认移出' }))

  expect(await screen.findByText('已将「创建采集任务」移出配置（即时写入）')).toBeVisible()
  expect(screen.queryByRole('button', { name: /撤销/ })).not.toBeInTheDocument()
  const reAddBtn = await screen.findByRole('button', { name: '重新手动添加' })
  await waitFor(() => expect(reAddBtn).toBeEnabled())
  fireEvent.click(reAddBtn)
  expect(await screen.findByText('已将「创建采集任务」以手动添加方式重新加入当前清单。')).toBeVisible()
  close()
})

it('returns to the immutable origin candidate A even after another member adopts candidate B', async () => {
  const adoptedA = { ...makeCandidate([autoWithEvidence, manualItem], 'adopted-v1'), editable: false }
  const adoptedB = { ...makeCandidate([autoReasonOnly], 'candidate-b'), editable: false }
  slot = { ...slot, candidateId: 'adopted-v1', currentToken: 'adopt-a', interfaceConfig: adoptedA.interfaceConfig }
  adoptedCandidates.set('adopted-v1', adoptedA)
  extraCandidate = adoptedB
  const { client, close } = mount()
  await screen.findByText('创建采集任务')

  fireEvent.click(screen.getByRole('button', { name: '移出接口 创建采集任务' }))
  const dialog = (await screen.findByText('移出当前接口配置？')).closest('.ant-modal') as HTMLElement
  expect(within(dialog).getByText(/原当前采用版本保持不变/)).toBeInTheDocument()
  expect(within(dialog).queryByText(/无法直接恢复自动来源/)).not.toBeInTheDocument()
  fireEvent.click(within(dialog).getByRole('button', { name: '确认移出' }))

  const returnBtn = await screen.findByRole('button', { name: '返回原版本' })
  expect(screen.queryByRole('button', { name: /撤销/ })).not.toBeInTheDocument()

  // Another member adopts candidate B while user is inspecting the derived candidate
  slot = { ...slot, candidateId: 'candidate-b', currentToken: 'adopt-b', interfaceConfig: adoptedB.interfaceConfig }
  act(() => { client.setQueryData(configCurrentKey('req'), slot) })

  // Returning to origin opens immutable candidate A (adopted-v1), NOT the new current slot B
  fireEvent.click(returnBtn)
  expect(await screen.findByText('创建采集任务')).toBeVisible()
  expect(screen.queryByText('分页查询任务列表')).not.toBeInTheDocument()
  expect(screen.getByText(/当前查看候选 adopted-/)).toBeVisible()
  expect(screen.getByLabelText('当前查看')).toHaveTextContent(/候选.*adopted-/)
  close()
})

it('preserves removal context across close/reopen during uncertain replay and blocks undo after version drift', async () => {
  candidate = makeCandidate([autoWithEvidence, manualItem], 'version-2')
  patchReply = async () => ok({ reason: 'timeout' }, 408)
  const first = mount()
  fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))
  await screen.findByText('推送心跳超时告警回调')

  fireEvent.click(screen.getByRole('button', { name: '移出接口 推送心跳超时告警回调' }))
  const dialog = (await screen.findByText('移出当前接口配置？')).closest('.ant-modal') as HTMLElement
  fireEvent.click(within(dialog).getByRole('button', { name: '确认移出' }))
  await within(dialog).findByRole('button', { name: '重试上次请求' })
  const originalBody = writes('/candidates/version-2')[0].body
  first.close()

  // Reopen with same QueryClient; uncertain replay still restores notice using cached metadata
  patchReply = undefined
  const second = mount(first.client)
  fireEvent.click(await screen.findByRole('button', { name: '重试上次请求' }))
  await waitFor(() => expect(writes('/candidates/version-2')).toHaveLength(2))
  expect(writes('/candidates/version-2')[1].body).toEqual(originalBody)
  expect(await screen.findByText('已将「推送心跳超时告警回调」移出配置（即时写入）')).toBeVisible()
  await waitFor(() => expect(screen.getByRole('button', { name: '撤销移出' })).toBeEnabled())

  // External version drift disables undo so it cannot write to a different version
  candidate = { ...candidate!, candidateToken: 'external-drift-token' }
  act(() => { second.client.setQueryData(configDetailKey('req', 'version-2'), candidate) })
  expect(await screen.findByText('当前候选版本已变化，无法直接针对此移出执行恢复。')).toBeVisible()
  expect(screen.getByRole('button', { name: '撤销移出' })).toBeDisabled()
  expect(writes('/candidates/version-2')).toHaveLength(2)
  second.close()
})

it('uses neutral running copy when observing external latest run B after local run A finishes', async () => {
  const { close } = mount()
  const actions = screen.getByRole('region', { name: '阶段操作' })
  fireEvent.click(await within(actions).findByRole('button', { name: '重新匹配' }))
  expect(await screen.findByText('创建采集任务')).toBeVisible()

  // Local run A finished (exact query remains enabled); now external run B starts on latest
  latestAttempt = { attemptId: 'external-run-b', status: 'running' }
  fireEvent.click(screen.getByRole('button', { name: '刷新' }))

  expect(await screen.findByText('正在从关联接口库捕获需求接口…')).toBeVisible()
  expect(screen.getByRole('log')).toHaveTextContent(/external/)
  expect(screen.getByText(/完成后可在右侧阶段栏查看新候选/)).toBeVisible()
  expect(screen.queryByText(/自动打开/)).not.toBeInTheDocument()
  close()
})

it('disables and preserves return-to-origin while busy instead of clearing the notice', async () => {
  const adoptedA = { ...makeCandidate([autoWithEvidence, manualItem], 'adopted-v1'), editable: false }
  slot = { ...slot, candidateId: 'adopted-v1', currentToken: 'adopt-a', interfaceConfig: adoptedA.interfaceConfig }
  adoptedCandidates.set('adopted-v1', adoptedA)
  let cancelConnection: ((reason?: unknown) => void) | undefined
  chooseConnection.mockImplementationOnce(() => new Promise<string>((_, reject) => { cancelConnection = reject }))
  const { close } = mount()
  await screen.findByText('创建采集任务')

  fireEvent.click(screen.getByRole('button', { name: '移出接口 创建采集任务' }))
  const dialog = (await screen.findByText('移出当前接口配置？')).closest('.ant-modal') as HTMLElement
  fireEvent.click(within(dialog).getByRole('button', { name: '确认移出' }))
  const returnBtn = await screen.findByRole('button', { name: '返回原版本' })
  expect(returnBtn).toBeEnabled()

  // Enter selectionBusy via in-flight connection choice for rematch
  const actions = screen.getByRole('region', { name: '阶段操作' })
  fireEvent.click(within(actions).getByRole('button', { name: '重新匹配' }))
  await waitFor(() => expect(screen.getByRole('button', { name: '返回原版本' })).toBeDisabled())
  fireEvent.click(screen.getByRole('button', { name: '返回原版本' }))
  expect(screen.getByRole('button', { name: '返回原版本' })).toBeInTheDocument()

  // Cancel connection choice -> idle again -> return-to-origin still works
  act(() => { cancelConnection?.(new Error('已取消操作')) })
  await waitFor(() => expect(screen.getByRole('button', { name: '返回原版本' })).toBeEnabled())
  fireEvent.click(screen.getByRole('button', { name: '返回原版本' }))
  expect(await screen.findByText('创建采集任务')).toBeVisible()
  close()
})

function mountWithRealLlmPicker(client = new QueryClient({ defaultOptions: { queries: { retry: false } } })) {
  const body = document.createElement('div')
  const footer = document.createElement('div')
  document.body.append(body, footer)
  function Host() {
    const personalLlm = usePersonalLlmChoice('project')
    return (
      <>
        {personalLlm.dialog}
        <InterfaceConfigWorkspace
          open
          projectId="project"
          requirementId="req"
          actorId="actor"
          onClose={() => undefined}
          chooseConnection={personalLlm.choose}
          onOpenExtraction={onOpenExtraction}
          inspectorContainer={body}
          inspectorActionContainer={footer}
        />
      </>
    )
  }
  const result = render(
    <TestThemeProvider>
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <Host />
        </MemoryRouter>
      </QueryClientProvider>
    </TestThemeProvider>,
  )
  return { client, close: () => { result.unmount(); body.remove(); footer.remove() } }
}

it('opens the model picker before sidebar rematch even with a single active connection, handles cancel cleanly, and sends strict ConfigRun body', async () => {
  llmConnections = [
    { connectionId: 'llm-solo', name: '唯一本人模型', status: 'active', modelId: 'gpt-5-mini' },
    { connectionId: 'llm-off', name: '停用模型', status: 'disabled', modelId: 'old-model' },
  ]
  slot = { ...slot, candidateId: 'adopted-v1', currentToken: 'adopt-token', interfaceConfig: listing([autoWithEvidence]) }
  const { close } = mountWithRealLlmPicker()
  await screen.findByText('创建采集任务')

  const actions = screen.getByRole('region', { name: '阶段操作' })
  fireEvent.click(within(actions).getByRole('button', { name: '重新匹配' }))

  // Modal opens even when only one active connection exists; no request is sent before confirm
  expect(await screen.findByText('选择本人 LLM 授权')).toBeInTheDocument()
  expect(writes('/candidate-run')).toHaveLength(0)
  const soloRadio = await screen.findByRole('radio', { name: /唯一本人模型/ })
  expect(soloRadio).not.toBeChecked()
  expect(screen.queryByRole('radio', { name: /停用模型/ })).not.toBeInTheDocument()
  expect(screen.getByRole('button', { name: '确认运行' })).toBeDisabled()

  // Cancel closes picker without sending any request or displaying an error alert
  fireEvent.click(screen.getByRole('button', { name: /^取\s*消$/ }))
  await waitFor(() => expect(screen.queryByText('选择本人 LLM 授权')).not.toBeInTheDocument())
  expect(writes('/candidate-run')).toHaveLength(0)
  expect(within(actions).queryByRole('alert')).not.toBeInTheDocument()

  // Reopen, explicitly pick connection, confirm -> sends exact ConfigRun payload
  fireEvent.click(within(actions).getByRole('button', { name: '重新匹配' }))
  fireEvent.click(await screen.findByRole('radio', { name: /唯一本人模型/ }))
  expect(screen.getByRole('button', { name: '确认运行' })).toBeEnabled()
  fireEvent.click(screen.getByRole('button', { name: '确认运行' }))

  await waitFor(() => expect(writes('/candidate-run')).toHaveLength(1))
  const sent = writes('/candidate-run')[0].body
  expect(sent).toEqual({
    requestId: expect.any(String),
    connectionId: 'llm-solo',
    base: { kind: 'current', expectedCurrentToken: 'adopt-token' },
  })
  close()
})

it('requires model selection from empty state, legacy empty attempt, and legacy seed rematch entries', async () => {
  // 1) Initial empty state main panel rematch
  const first = mountWithRealLlmPicker()
  const emptyRegion = await screen.findByLabelText('空接口配置')
  fireEvent.click(within(emptyRegion).getByRole('button', { name: '重新匹配' }))
  expect(await screen.findByText('选择本人 LLM 授权')).toBeInTheDocument()
  expect(writes('/candidate-run')).toHaveLength(0)
  fireEvent.click(await screen.findByRole('radio', { name: /本人模型 B/ }))
  fireEvent.click(screen.getByRole('button', { name: '确认运行' }))
  await waitFor(() => expect(writes('/candidate-run')).toHaveLength(1))
  expect(writes('/candidate-run')[0].body).toEqual({
    requestId: expect.any(String),
    connectionId: 'llm-b',
    base: { kind: 'current', expectedCurrentToken: 'slot-token' },
  })
  first.close()

  // 2) Legacy empty attempt (zero-hit empty panel) -> sends retryAttemptId with selected connection
  attempt = { attemptId: 'empty-legacy-1', status: 'empty', warnings: ['partial_catalog', 'direct_reference_unresolved'] }
  candidate = null
  const second = mountWithRealLlmPicker()
  const emptyAttemptRegion = await screen.findByLabelText('未产出候选空态')
  expect(within(emptyAttemptRegion).getByText('上次捕获未产生新候选')).toBeVisible()
  expect(screen.queryByText(/0 命中/)).not.toBeInTheDocument()
  fireEvent.click(within(emptyAttemptRegion).getByRole('button', { name: '重新匹配' }))
  expect(await screen.findByText('选择本人 LLM 授权')).toBeInTheDocument()
  expect(writes('/candidate-run')).toHaveLength(1)
  fireEvent.click(await screen.findByRole('radio', { name: /本人模型 A/ }))
  fireEvent.click(screen.getByRole('button', { name: '确认运行' }))
  await waitFor(() => expect(writes('/candidate-run')).toHaveLength(2))
  expect(writes('/candidate-run')[1].body).toEqual({
    requestId: expect.any(String),
    connectionId: 'llm-a',
    retryAttemptId: 'empty-legacy-1',
  })
  second.close()

  // 3) Online legacy seed (no adopted candidate yet) -> sidebar rematch preserves legacy base
  attempt = null
  candidate = null
  slot = {
    ...slot,
    candidateId: null,
    legacySeed: {
      kind: 'manual_task',
      taskId: 'legacy-task-1',
      seedToken: 'legacy-seed-tok',
      interfaceCount: 1,
      interfaceConfig: listing([manualItem]),
    },
  }
  const third = mountWithRealLlmPicker()
  await screen.findByText('推送心跳超时告警回调')
  const actions = screen.getByRole('region', { name: '阶段操作' })
  fireEvent.click(within(actions).getByRole('button', { name: '重新匹配' }))
  fireEvent.click(await screen.findByRole('radio', { name: /本人模型 B/ }))
  fireEvent.click(screen.getByRole('button', { name: '确认运行' }))
  await waitFor(() => expect(writes('/candidate-run')).toHaveLength(3))
  expect(writes('/candidate-run')[2].body).toEqual({
    requestId: expect.any(String),
    connectionId: 'llm-b',
    base: {
      kind: 'legacy',
      legacySource: { kind: 'manual_task', taskId: 'legacy-task-1', expectedSeedToken: 'legacy-seed-tok' },
    },
  })
  third.close()
})

it('requires model selection from both failed-state panel and 304px sidebar retry alert, and resets selection across opens', async () => {
  attempt = { attemptId: 'failed-99', status: 'failed', errorMessage: '上游模型调用超时' }
  const { close } = mountWithRealLlmPicker()
  expect(await screen.findByText('自动捕获接口未完成')).toBeVisible()

  // Failed panel "一键重试匹配" opens model picker; cancel leaves failed panel intact with 0 requests
  fireEvent.click(screen.getByRole('button', { name: /一键重试匹配/ }))
  expect(await screen.findByText('选择本人 LLM 授权')).toBeInTheDocument()
  expect(writes('/candidate-run')).toHaveLength(0)
  fireEvent.click(screen.getByRole('button', { name: /^取\s*消$/ }))
  await waitFor(() => expect(screen.queryByText('选择本人 LLM 授权')).not.toBeInTheDocument())
  expect(writes('/candidate-run')).toHaveLength(0)
  expect(screen.getByText('自动捕获接口未完成')).toBeVisible()

  // 304px sidebar alert "重试" opens model picker and submits chosen model + retryAttemptId
  const actions = screen.getByRole('region', { name: '阶段操作' })
  fireEvent.click(within(actions).getByRole('button', { name: '重试' }))
  fireEvent.click(await screen.findByRole('radio', { name: /本人模型 B/ }))
  fireEvent.click(screen.getByRole('button', { name: '确认运行' }))
  await waitFor(() => expect(writes('/candidate-run')).toHaveLength(1))
  expect(writes('/candidate-run')[0].body).toEqual({
    requestId: expect.any(String),
    connectionId: 'llm-b',
    retryAttemptId: 'failed-99',
  })

  // Wait for candidate result to load, then reopen rematch: previous selection must NOT persist
  await screen.findByText('创建采集任务')
  fireEvent.click(within(actions).getByRole('button', { name: '重新匹配' }))
  expect(await screen.findByText('选择本人 LLM 授权')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: '确认运行' })).toBeDisabled()
  fireEvent.click(await screen.findByRole('radio', { name: /本人模型 A/ }))
  fireEvent.click(screen.getByRole('button', { name: '确认运行' }))
  await waitFor(() => expect(writes('/candidate-run')).toHaveLength(2))
  expect(writes('/candidate-run')[1].body).toMatchObject({
    connectionId: 'llm-a',
    base: { kind: 'candidate', candidateId: 'version-2' },
  })
  close()
})

it('shows empty LLM connection guidance when no active personal connection is available', async () => {
  llmConnections = []
  const { close } = mountWithRealLlmPicker()
  const actions = screen.getByRole('region', { name: '阶段操作' })
  fireEvent.click(await within(actions).findByRole('button', { name: '重新匹配' }))
  expect(await screen.findByText('暂无可用的 LLM 连接')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: '确认运行' })).toBeDisabled()
  expect(writes('/candidate-run')).toHaveLength(0)
  fireEvent.click(screen.getByRole('button', { name: /^取\s*消$/ }))
  await waitFor(() => expect(screen.queryByText('选择本人 LLM 授权')).not.toBeInTheDocument())
  expect(within(actions).queryByRole('alert')).not.toBeInTheDocument()
  close()
})

it('preserves single-connection auto-select for adopt-and-continue and retry-extraction while requiring picker for rematch', async () => {
  llmConnections = [{ connectionId: 'llm-solo', name: '唯一本人模型', status: 'active', modelId: 'gpt-5-mini' }]
  candidate = makeCandidate([autoWithEvidence], 'version-2')
  const first = mountWithRealLlmPicker()
  fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))
  await screen.findByText('创建采集任务')

  // Adopt and continue with a single connection should auto-select without opening modal
  fireEvent.click(screen.getByRole('button', { name: /采用并生成接口用例/ }))
  await waitFor(() => expect(writes('/adoption')).toHaveLength(1))
  expect(writes('/adoption')[0].body).toMatchObject({ continueAfter: true, connectionId: 'llm-solo' })
  expect(screen.queryByText('选择本人 LLM 授权')).not.toBeInTheDocument()
  first.close()

  // Retry extraction with a single connection should auto-select without opening modal
  candidate = null
  slot = {
    ...slot,
    candidateId: 'config-a',
    currentToken: 'token-a',
    interfaceConfig: listing([manualItem]),
    capabilities: { unifiedEnabled: false, matchEnabled: false },
  }
  continuation = {
    candidateId: 'config-a',
    snapshotId: 'snapshot-a',
    contentToken: 'token-a',
    attemptId: null,
    errorCode: 'continuation_not_queued',
  }
  extractReply = body => {
    continuation = { ...continuation!, attemptId: 'extract-a2', errorCode: '' }
    return ok({ requestId: body.requestId, attemptId: 'extract-a2', replayed: false })
  }
  const second = mountWithRealLlmPicker()
  fireEvent.click(await screen.findByRole('button', { name: '重试提取' }))
  await waitFor(() => expect(onOpenExtraction).toHaveBeenCalledWith(expect.objectContaining({ attemptId: 'extract-a2' })))
  expect(screen.queryByText('选择本人 LLM 授权')).not.toBeInTheDocument()
  second.close()
})

it('rejects stale empty-slot or drifted-version rematch when current updates while the model picker is open', async () => {
  // 1) Empty uninitialized slot -> teammate adopts while picker is open -> must NOT send base-less request
  const first = mountWithRealLlmPicker()
  const actions = screen.getByRole('region', { name: '阶段操作' })
  fireEvent.click(await within(actions).findByRole('button', { name: '重新匹配' }))
  expect(await screen.findByText('选择本人 LLM 授权')).toBeInTheDocument()

  const teammateAdopted = makeCandidate([autoWithEvidence], 'teammate-v1')
  slot = { ...slot, candidateId: 'teammate-v1', currentToken: 'teammate-tok', interfaceConfig: teammateAdopted.interfaceConfig }
  act(() => { first.client.setQueryData(configCurrentKey('req'), slot) })

  fireEvent.click(await screen.findByRole('radio', { name: /本人模型 A/ }))
  fireEvent.click(screen.getByRole('button', { name: '确认运行' }))
  expect(await screen.findByText('配置版本已变化，请复核后重试。')).toBeVisible()
  expect(writes('/candidate-run')).toHaveLength(0)
  first.close()

  // 2) Candidate view -> candidateToken drifts while picker is open -> rejected locally
  slot = { ...slot, candidateId: null, currentToken: 'slot-token', interfaceConfig: undefined }
  candidate = makeCandidate([autoWithEvidence], 'version-2')
  const second = mountWithRealLlmPicker()
  fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))
  await screen.findByText('创建采集任务')
  const secondActions = screen.getByRole('region', { name: '阶段操作' })
  fireEvent.click(within(secondActions).getByRole('button', { name: '重新匹配' }))
  expect(await screen.findByText('选择本人 LLM 授权')).toBeInTheDocument()

  candidate = { ...candidate, candidateToken: 'drifted-token' }
  act(() => { second.client.setQueryData(configDetailKey('req', 'version-2'), candidate) })

  fireEvent.click(await screen.findByRole('radio', { name: /本人模型 B/ }))
  fireEvent.click(screen.getByRole('button', { name: '确认运行' }))
  expect(await screen.findByText('配置版本已变化，请复核后重试。')).toBeVisible()
  expect(writes('/candidate-run')).toHaveLength(0)
  second.close()
})

it('uses current candidate base on main and sidebar rematch after emptying a manual candidate even when latest attempt is historical empty, while sidebar retry keeps retryAttemptId', async () => {
  attempt = { attemptId: 'empty-legacy-1', status: 'empty' }
  candidate = makeCandidate([], 'version-2')
  const { close } = mountWithRealLlmPicker()

  // Select the emptied manual candidate
  fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))
  const manualEmptyRegion = await screen.findByLabelText('空白接口清单')

  // 1) Main panel "重新匹配" uses candidate base + token (preserving exclusions), NOT retryAttemptId
  fireEvent.click(within(manualEmptyRegion).getByRole('button', { name: '重新匹配' }))
  fireEvent.click(await screen.findByRole('radio', { name: /本人模型 A/ }))
  fireEvent.click(screen.getByRole('button', { name: '确认运行' }))
  await waitFor(() => expect(writes('/candidate-run')).toHaveLength(1))
  expect(writes('/candidate-run')[0].body).toEqual({
    requestId: expect.any(String),
    connectionId: 'llm-a',
    base: {
      kind: 'candidate',
      candidateId: 'version-2',
      expectedAttemptId: 'attempt-version-2',
      expectedCandidateToken: 'token-version-2',
    },
  })
  close()

  // 2) Sidebar "重新匹配" uses the same candidate base, while explicit sidebar alert "重试" keeps retryAttemptId
  attempt = { attemptId: 'empty-legacy-1', status: 'empty' }
  candidate = makeCandidate([], 'version-2')
  const second = mountWithRealLlmPicker()
  fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))
  await screen.findByLabelText('空白接口清单')
  const actions = screen.getByRole('region', { name: '阶段操作' })
  fireEvent.click(within(actions).getByRole('button', { name: '重试' }))
  fireEvent.click(await screen.findByRole('radio', { name: /本人模型 B/ }))
  fireEvent.click(screen.getByRole('button', { name: '确认运行' }))
  await waitFor(() => expect(writes('/candidate-run')).toHaveLength(2))
  expect(writes('/candidate-run')[1].body).toEqual({
    requestId: expect.any(String),
    connectionId: 'llm-b',
    retryAttemptId: 'empty-legacy-1',
  })
  second.close()
})

it('restores focus to keyboard trigger on cancel, prevents stale parent modal after unmount/remount, and deduplicates concurrent clicks', async () => {
  const user = userEvent.setup()
  llmConnections = [{ connectionId: 'llm-solo', name: '唯一本人模型', status: 'active', modelId: 'gpt-5-mini' }]
  slot = { ...slot, candidateId: 'adopted-v1', currentToken: 'adopt-tok', interfaceConfig: listing([autoWithEvidence]) }

  // 1) Keyboard open + cancel restores focus to trigger button instead of body
  const first = mountWithRealLlmPicker()
  await screen.findByText('创建采集任务')
  const actions = screen.getByRole('region', { name: '阶段操作' })
  const rematchBtn = within(actions).getByRole('button', { name: '重新匹配' })
  rematchBtn.focus()
  expect(rematchBtn).toHaveFocus()
  await user.keyboard('{Enter}')
  expect(await screen.findByText('选择本人 LLM 授权')).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: /^取\s*消$/ }))
  await waitFor(() => expect(screen.queryByText('选择本人 LLM 授权')).not.toBeInTheDocument())
  await waitFor(() => expect(rematchBtn).toHaveFocus())
  expect(writes('/candidate-run')).toHaveLength(0)

  // 2) Concurrent rapid clicks on rematch and confirm send at most one POST /candidate-run
  fireEvent.click(rematchBtn)
  fireEvent.click(rematchBtn)
  expect(await screen.findAllByText('选择本人 LLM 授权')).toHaveLength(1)
  fireEvent.click(await screen.findByRole('radio', { name: /唯一本人模型/ }))
  const confirmBtn = screen.getByRole('button', { name: '确认运行' })
  fireEvent.click(confirmBtn)
  fireEvent.click(confirmBtn)
  await waitFor(() => expect(writes('/candidate-run')).toHaveLength(1))
  first.close()

  // 3) Parent holds usePersonalLlmChoice while workspace unmounts (e.g. panorama overview error) and remounts: no stale modal or request
  const body = document.createElement('div')
  const footer = document.createElement('div')
  document.body.append(body, footer)
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  let setFailedOverview!: (failed: boolean) => void
  function PanoramaLikeHost() {
    const personalLlm = usePersonalLlmChoice('project')
    const [overviewFailed, setOverviewFailed] = useState(false)
    setFailedOverview = setOverviewFailed
    if (overviewFailed) return <div>概览读取失败</div>
    return (
      <>
        {personalLlm.dialog}
        <InterfaceConfigWorkspace
          open
          projectId="project"
          requirementId="req"
          actorId="actor"
          onClose={() => undefined}
          chooseConnection={personalLlm.choose}
          onOpenExtraction={onOpenExtraction}
          inspectorContainer={body}
          inspectorActionContainer={footer}
        />
      </>
    )
  }
  const rendered = render(
    <TestThemeProvider>
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <PanoramaLikeHost />
        </MemoryRouter>
      </QueryClientProvider>
    </TestThemeProvider>,
  )
  await screen.findByText('创建采集任务')
  fireEvent.click(within(screen.getByRole('region', { name: '阶段操作' })).getByRole('button', { name: '重新匹配' }))
  expect(await screen.findByText('选择本人 LLM 授权')).toBeInTheDocument()

  // Simulate overview background error unmounting workspace & dialog while parent hook stays mounted
  act(() => { setFailedOverview(true) })
  expect(screen.getByText('概览读取失败')).toBeVisible()

  // Recover overview -> remount workspace & dialog: stale modal must NOT reappear and no request is sent
  act(() => { setFailedOverview(false) })
  await screen.findByText('创建采集任务')
  expect(screen.queryByText('选择本人 LLM 授权')).not.toBeInTheDocument()
  expect(writes('/candidate-run')).toHaveLength(1)
  rendered.unmount()
  body.remove()
  footer.remove()
})

it('actively fetches fresh GET /current for empty-slot rematch (uninitialized, initialized, delayed focus, capability loss, and 409 conflict)', async () => {
  // 1) Uninitialized empty slot with NO focus event: teammate adopts on server while picker is open
  slot = { ...slot, candidateId: null, currentToken: 'uninitialized', interfaceConfig: undefined }
  const first = mountWithRealLlmPicker()
  const actions = screen.getByRole('region', { name: '阶段操作' })
  fireEvent.click(await within(actions).findByRole('button', { name: '重新匹配' }))
  expect(await screen.findByText('选择本人 LLM 授权')).toBeInTheDocument()

  // Update server state ONLY (no focus event, no manual setQueryData)
  slot = { ...slot, candidateId: 'teammate-v1', currentToken: 'teammate-tok', interfaceConfig: listing([autoWithEvidence]) }
  fireEvent.click(await screen.findByRole('radio', { name: /本人模型 A/ }))
  fireEvent.click(screen.getByRole('button', { name: '确认运行' }))
  expect(await screen.findByText('配置版本已变化，请复核后重试。')).toBeVisible()
  expect(writes('/candidate-run')).toHaveLength(0)
  first.close()

  // 2) Delayed in-flight focus GET /current + delayed fresh GET /current: waits for fresh GET before sending uninitialized token
  slot = { ...slot, candidateId: null, currentToken: 'uninitialized', interfaceConfig: undefined }
  let currentCalls = 0
  let releaseFreshCurrent!: () => void
  let focusAborted = false
  currentReply = signal => {
    currentCalls += 1
    if (currentCalls === 1) return ok(slot)
    if (currentCalls === 2) {
      return new Promise<Response>((_, reject) => {
        signal?.addEventListener('abort', () => {
          focusAborted = true
          reject(new DOMException('Aborted', 'AbortError'))
        }, { once: true })
      })
    }
    return new Promise<Response>(resolve => {
      releaseFreshCurrent = () => resolve(ok(slot))
    })
  }
  const second = mountWithRealLlmPicker()
  const secondActions = screen.getByRole('region', { name: '阶段操作' })
  fireEvent.click(await within(secondActions).findByRole('button', { name: '重新匹配' }))
  expect(await screen.findByText('选择本人 LLM 授权')).toBeInTheDocument()

  // Trigger an in-flight background GET /current (call #2) via window focus
  act(() => { focusManager.setFocused(false); focusManager.setFocused(true) })
  await waitFor(() => expect(currentCalls).toBe(2))

  // Confirm while call #2 is pending -> cancels #2, issues fresh #3, and does NOT POST until #3 settles
  fireEvent.click(await screen.findByRole('radio', { name: /本人模型 B/ }))
  fireEvent.click(screen.getByRole('button', { name: '确认运行' }))
  await waitFor(() => expect(currentCalls).toBe(3))
  expect(focusAborted).toBe(true)
  expect(writes('/candidate-run')).toHaveLength(0)

  act(() => { releaseFreshCurrent() })
  await waitFor(() => expect(writes('/candidate-run')).toHaveLength(1))
  expect(writes('/candidate-run')[0].body).toEqual({
    requestId: expect.any(String),
    connectionId: 'llm-b',
    base: { kind: 'current', expectedCurrentToken: 'uninitialized' },
  })
  second.close()

  // 3) Initialized empty slot (no adopted config) sends its currentToken and surfaces server 409 concurrent_change
  currentReply = undefined
  slot = { ...slot, candidateId: null, currentToken: 'init-empty-hex-1', interfaceConfig: undefined }
  candidateRunReply = () => ok({ reason: 'concurrent_change' }, 409)
  const third = mountWithRealLlmPicker()
  const thirdActions = screen.getByRole('region', { name: '阶段操作' })
  fireEvent.click(await within(thirdActions).findByRole('button', { name: '重新匹配' }))
  fireEvent.click(await screen.findByRole('radio', { name: /本人模型 A/ }))
  fireEvent.click(screen.getByRole('button', { name: '确认运行' }))
  await waitFor(() => expect(writes('/candidate-run')).toHaveLength(2))
  expect(writes('/candidate-run')[1].body).toEqual({
    requestId: expect.any(String),
    connectionId: 'llm-a',
    base: { kind: 'current', expectedCurrentToken: 'init-empty-hex-1' },
  })
  expect(await screen.findByText('配置已被更新。已刷新最新版本，请复核后重试。')).toBeVisible()
  third.close()

  // 4) Match capability disabled on fresh GET /current blocks submission
  candidateRunReply = undefined
  slot = { ...slot, candidateId: null, currentToken: 'uninitialized', capabilities: { unifiedEnabled: true, matchEnabled: true } }
  const fourth = mountWithRealLlmPicker()
  const fourthActions = screen.getByRole('region', { name: '阶段操作' })
  fireEvent.click(await within(fourthActions).findByRole('button', { name: '重新匹配' }))
  expect(await screen.findByText('选择本人 LLM 授权')).toBeInTheDocument()
  slot = { ...slot, capabilities: { unifiedEnabled: true, matchEnabled: false } }
  fireEvent.click(await screen.findByRole('radio', { name: /本人模型 A/ }))
  fireEvent.click(screen.getByRole('button', { name: '确认运行' }))
  expect(await within(fourthActions).findByText(/自动捕获暂未启用/)).toBeVisible()
  expect(writes('/candidate-run')).toHaveLength(2)
  fourth.close()
})

it('checks fresh GET /current before main-panel historical empty fallback and rejects when externally adopted', async () => {
  slot = { ...slot, candidateId: null, currentToken: 'uninitialized', interfaceConfig: undefined }
  attempt = { attemptId: 'empty-legacy-1', status: 'empty' }
  const { close } = mountWithRealLlmPicker()
  const emptyAttemptRegion = await screen.findByLabelText('未产出候选空态')

  fireEvent.click(within(emptyAttemptRegion).getByRole('button', { name: '重新匹配' }))
  expect(await screen.findByText('选择本人 LLM 授权')).toBeInTheDocument()

  // Another member adopts while picker is open (no focus event)
  slot = { ...slot, candidateId: 'adopted-ext', currentToken: 'ext-tok', interfaceConfig: listing([autoWithEvidence]) }
  fireEvent.click(await screen.findByRole('radio', { name: /本人模型 A/ }))
  fireEvent.click(screen.getByRole('button', { name: '确认运行' }))
  expect(await screen.findByText('配置版本已变化，请复核后重试。')).toBeVisible()
  expect(writes('/candidate-run')).toHaveLength(0)
  close()
})

it('allows explicit sidebar historical retry once with chosen connection even when current or candidate detail refresh fails', async () => {
  // 1) Current refresh fails while latest attempt is failed -> explicit sidebar "重试" still succeeds without false version-change error
  attempt = { attemptId: 'failed-99', status: 'failed', errorMessage: '上游模型调用超时' }
  let failNextCurrent = false
  currentReply = () => (failNextCurrent ? ok({ message: '暂时不可用' }, 500) : ok(slot))
  const first = mountWithRealLlmPicker()
  await screen.findByText('自动捕获接口未完成')

  failNextCurrent = true
  fireEvent.click(screen.getByRole('button', { name: '刷新' }))
  expect(await screen.findByRole('button', { name: '重试读取' })).toBeVisible()

  const actions = screen.getByRole('region', { name: '阶段操作' })
  fireEvent.click(within(actions).getByRole('button', { name: '重试' }))
  fireEvent.click(await screen.findByRole('radio', { name: /本人模型 B/ }))
  failNextCurrent = false
  fireEvent.click(screen.getByRole('button', { name: '确认运行' }))
  await waitFor(() => expect(writes('/candidate-run')).toHaveLength(1))
  expect(writes('/candidate-run')[0].body).toEqual({
    requestId: expect.any(String),
    connectionId: 'llm-b',
    retryAttemptId: 'failed-99',
  })
  expect(screen.queryByText('配置版本已变化，请复核后重试。')).not.toBeInTheDocument()
  first.close()

  // 2) Candidate detail refresh fails while latest attempt is historical empty -> explicit sidebar "重试" still succeeds once
  currentReply = undefined
  attempt = { attemptId: 'empty-legacy-2', status: 'empty' }
  candidate = makeCandidate([autoWithEvidence], 'version-2')
  let failCandidate = false
  candidateDetailReply = () => (failCandidate ? ok({ message: '候选读取失败' }, 500) : ok(candidate))
  const second = mountWithRealLlmPicker()
  fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))
  await screen.findByText('创建采集任务')

  failCandidate = true
  fireEvent.click(screen.getByRole('button', { name: '刷新' }))
  expect(await screen.findByRole('button', { name: '重试读取' })).toBeVisible()

  const secondActions = screen.getByRole('region', { name: '阶段操作' })
  fireEvent.click(within(secondActions).getByRole('button', { name: '重试' }))
  fireEvent.click(await screen.findByRole('radio', { name: /本人模型 A/ }))
  failCandidate = false
  fireEvent.click(screen.getByRole('button', { name: '确认运行' }))
  await waitFor(() => expect(writes('/candidate-run')).toHaveLength(2))
  expect(writes('/candidate-run')[1].body).toEqual({
    requestId: expect.any(String),
    connectionId: 'llm-a',
    retryAttemptId: 'empty-legacy-2',
  })
  expect(screen.queryByText('配置版本已变化，请复核后重试。')).not.toBeInTheDocument()
  second.close()
})

it('removes top summary bar on adopted list while keeping toolbar actions, filter counts, sidebar status, and non-list/disabled feedback', async () => {
  const adopted = { ...makeCandidate([autoWithEvidence, autoReasonOnly, manualItem], 'adopted-v1'), editable: false }
  slot = { ...slot, candidateId: 'adopted-v1', currentToken: 'adopt-tok', interfaceConfig: adopted.interfaceConfig }
  adoptedCandidates.set('adopted-v1', adopted)
  const first = mount()

  expect(await screen.findByRole('table', { name: '已捕获接口清单' })).toBeVisible()
  expect(screen.queryByLabelText('捕获接口统计')).not.toBeInTheDocument()
  expect(screen.queryByText(/自动捕获 \d+ 个关联接口/)).not.toBeInTheDocument()
  expect(screen.queryByText(/共 \d+ 个已选接口$/)).not.toBeInTheDocument()

  // Filter toolbar holds source counts, filters, refresh, and manual add together
  const toolbar = screen.getByRole('toolbar', { name: '接口清单筛选与操作' })
  expect(within(toolbar).getByRole('button', { name: '全部 3' })).toBeVisible()
  expect(within(toolbar).getByRole('button', { name: '自动捕获 2' })).toBeVisible()
  expect(within(toolbar).getByRole('button', { name: '手动添加 1' })).toBeVisible()
  expect(within(toolbar).queryByText('当前采用')).not.toBeInTheDocument()
  expect(within(toolbar).getByRole('button', { name: '刷新' })).toBeEnabled()
  expect(within(toolbar).getByRole('button', { name: /从接口库手动添加/ })).toBeEnabled()

  // Right stage sidebar retains current adopted status & counts
  const focusCard = screen.getByLabelText('当前查看')
  expect(focusCard).toHaveTextContent('当前采用')
  expect(focusCard).toHaveTextContent('adopted-')
  expect(within(focusCard).getByLabelText('内容概况')).toHaveTextContent('2 自动捕获1 手动添加3 个接口')

  // Refresh in toolbar triggers refetch of current & latest
  const beforeCurrentCalls = calls.filter(c => c.path === '/current').length
  fireEvent.click(within(toolbar).getByRole('button', { name: '刷新' }))
  await waitFor(() => expect(calls.filter(c => c.path === '/current').length).toBeGreaterThan(beforeCurrentCalls))
  first.close()

  // Running state: top action toolbar keeps refresh enabled and disables manual add; inspecting list also disables manual add
  latestAttempt = { attemptId: 'run-busy-1', status: 'running' }
  const second = mount()
  expect(await screen.findByText('正在从关联接口库捕获需求接口…')).toBeVisible()
  const runningToolbar = screen.getByRole('toolbar', { name: '接口清单操作' })
  expect(within(runningToolbar).getByRole('button', { name: '刷新' })).toBeEnabled()
  expect(within(runningToolbar).getByRole('button', { name: /从接口库手动添加/ })).toBeDisabled()
  fireEvent.click(screen.getByRole('button', { name: '查看已有清单（3）' }))
  const listWhileRunning = await screen.findByRole('toolbar', { name: '接口清单筛选与操作' })
  expect(within(listWhileRunning).getByRole('button', { name: '刷新' })).toBeEnabled()
  expect(within(listWhileRunning).getByRole('button', { name: /从接口库手动添加/ })).toBeDisabled()
  second.close()

  // Loading state: top action toolbar shows loading refresh and disabled manual add while pending
  latestAttempt = null
  let releaseCurrent!: () => void
  currentReply = () => new Promise<Response>(resolve => { releaseCurrent = () => resolve(ok(slot)) })
  const third = mount()
  const loadingToolbar = screen.getByRole('toolbar', { name: '接口清单操作' })
  expect(within(loadingToolbar).getByRole('button', { name: /刷新/ })).toBeInTheDocument()
  expect(within(loadingToolbar).queryByRole('button', { name: /从接口库手动添加/ })).not.toBeInTheDocument()
  act(() => { releaseCurrent() })
  expect(await screen.findByRole('toolbar', { name: '接口清单筛选与操作' })).toBeVisible()
  third.close()

  // Current detail failure disables manual add in toolbar while keeping refresh & retry available
  currentReply = undefined
  adoptedCandidates.delete('adopted-v1')
  adoptedDetailReply = async () => ok({ message: 'token fail' }, 500)
  const fourth = mount()
  expect(await screen.findByText('读取当前版本编辑令牌失败')).toBeVisible()
  const degradedToolbar = screen.getByRole('toolbar', { name: '接口清单筛选与操作' })
  expect(within(degradedToolbar).getByRole('button', { name: '刷新' })).toBeEnabled()
  expect(within(degradedToolbar).getByRole('button', { name: /从接口库手动添加/ })).toBeDisabled()
  fourth.close()

  // Legacy seed footer accurately labels historical config instead of adopted version
  adoptedDetailReply = undefined
  slot = {
    ...slot,
    candidateId: null,
    interfaceConfig: undefined,
    legacySeed: {
      kind: 'manual_task',
      taskId: 'legacy-seed-1',
      seedToken: 'seed-tok-1',
      interfaceCount: 1,
      interfaceConfig: listing([manualItem]),
    },
  }
  const fifth = mount()
  expect(await screen.findByText('当前查看历史配置，修改将自动创建新候选')).toBeVisible()
  fifth.close()
})

it('preserves version identity in non-list states (including succeeded zero-hit candidate), keeps refresh focus across list/status switches, and avoids duplicate disabled auxiliary add buttons', async () => {
  const user = userEvent.setup()

  // 1) Succeeded zero-hit candidate keeps its candidate identity in the main workspace footer (visible even when sidebar is collapsed)
  candidate = { ...makeCandidate([], 'version-2'), emptyFromCapture: true }
  attempt = { attemptId: 'att-zero-88', status: 'succeeded', candidateId: 'version-2' }
  const first = mount()
  fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))
  expect(await screen.findByLabelText('零命中空态')).toBeVisible()
  const dialog = screen.getByRole('dialog', { name: '接口配置' })
  const zeroFooter = within(dialog).getByRole('contentinfo')
  expect(zeroFooter).toHaveTextContent(/当前查看候选 version-/)
  expect(zeroFooter).toHaveTextContent(/共 0 个已选接口/)
  // Writable zero-hit candidate exposes enabled add buttons in both toolbar and empty card
  expect(within(screen.getByLabelText('零命中空态')).getByRole('button', { name: /从接口库手动添加/ })).toBeEnabled()
  first.close()

  // 2) Refresh button stays mounted and retains keyboard focus across list -> running -> list transitions
  candidate = null
  attempt = { attemptId: 'att-ok-1', status: 'succeeded', candidateId: 'adopted-v1' }
  latestAttempt = undefined
  const adopted = { ...makeCandidate([autoWithEvidence, manualItem], 'adopted-v1'), editable: false }
  slot = { ...slot, candidateId: 'adopted-v1', currentToken: 'adopt-focus', interfaceConfig: adopted.interfaceConfig }
  adoptedCandidates.set('adopted-v1', adopted)
  const second = mount()
  expect(await screen.findByRole('table', { name: '已捕获接口清单' })).toBeVisible()
  const listToolbar = screen.getByRole('toolbar', { name: '接口清单筛选与操作' })
  const refreshBtn = within(listToolbar).getByRole('button', { name: '刷新' })
  refreshBtn.focus()
  expect(refreshBtn).toHaveFocus()

  // Switch server to running and press Enter on focused refresh button -> list unmounts, status mounts, focus stays on refreshBtn
  latestAttempt = { attemptId: 'att-run-focus', status: 'running' }
  await user.keyboard('{Enter}')
  expect(await screen.findByText('正在从关联接口库捕获需求接口…')).toBeVisible()
  expect(screen.getByRole('toolbar', { name: '接口清单操作' })).toContainElement(refreshBtn)
  expect(refreshBtn.isConnected).toBe(true)
  expect(refreshBtn).toHaveFocus()
  // Adopted version identity remains visible in the main dialog footer during running state
  expect(within(screen.getByRole('dialog', { name: '接口配置' })).getByText(/当前查看已采用版本 adopted-/)).toBeVisible()

  // Switch server back to succeeded and press Enter again -> list mounts back, focus STILL stays on refreshBtn
  latestAttempt = { attemptId: 'att-ok-2', status: 'succeeded', candidateId: 'adopted-v1' }
  await user.keyboard('{Enter}')
  expect(await screen.findByRole('table', { name: '已捕获接口清单' })).toBeVisible()
  expect(screen.getByRole('toolbar', { name: '接口清单筛选与操作' })).toContainElement(refreshBtn)
  expect(refreshBtn.isConnected).toBe(true)
  expect(refreshBtn).toHaveFocus()
  second.close()

  // 3) Non-writable failed state hides auxiliary add button inside failed panel (no duplicate disabled button alongside toolbar)
  latestAttempt = undefined
  attempt = { attemptId: 'att-fail-aux', status: 'failed', errorMessage: '捕获失败测试' }
  adoptedCandidates.delete('adopted-v1')
  adoptedDetailReply = async () => ok({ message: 'token fail' }, 500)
  const third = mount()
  const failedRegion = await screen.findByLabelText('匹配失败状态')
  const failedToolbar = screen.getByRole('toolbar', { name: '接口清单操作' })
  expect(within(failedToolbar).getByRole('button', { name: /从接口库手动添加/ })).toBeDisabled()
  expect(within(failedRegion).queryByRole('button', { name: /从接口库手动添加/ })).not.toBeInTheDocument()
  expect(within(screen.getByRole('dialog', { name: '接口配置' })).getByText(/当前查看已采用版本 adopted-/)).toBeVisible()
  third.close()

  // 4) Non-writable empty state (currentDetail fails on empty adopted version -> neutral empty_list) also hides auxiliary add button
  attempt = null
  const emptyAdopted = { ...makeCandidate([], 'adopted-v1'), editable: false }
  slot = { ...slot, candidateId: 'adopted-v1', currentToken: 'adopt-empty', interfaceConfig: emptyAdopted.interfaceConfig }
  const fourth = mount()
  const emptyRegion = await screen.findByLabelText('空白接口清单')
  const emptyToolbar = screen.getByRole('toolbar', { name: '接口清单操作' })
  expect(within(emptyToolbar).getByRole('button', { name: /从接口库手动添加/ })).toBeDisabled()
  expect(within(emptyRegion).queryByRole('button', { name: /从接口库手动添加/ })).not.toBeInTheDocument()
  fourth.close()
})

it('uses shrinkable overflow-y-auto containers for running, failed, empty, and loading status panels so short viewports never clip the version footer', async () => {
  const assertScrollableStatusPanel = (panel: HTMLElement) => {
    expect(panel).toHaveClass('min-h-0', 'flex-1', 'overflow-y-auto')
    expect(panel.className).not.toMatch(/min-h-\[(260|360)px\]/)
    expect(within(screen.getByRole('dialog', { name: '接口配置' })).getByRole('contentinfo')).toBeVisible()
  }

  // 1) Failed panel
  attempt = { attemptId: 'att-short-fail', status: 'failed', errorMessage: '短视口失败验证' }
  const first = mount()
  assertScrollableStatusPanel(await screen.findByLabelText('匹配失败状态'))
  first.close()

  // 2) Succeeded zero-hit candidate panel
  attempt = { attemptId: 'att-short-zero', status: 'succeeded', candidateId: 'version-2' }
  candidate = { ...makeCandidate([], 'version-2'), emptyFromCapture: true }
  const second = mount()
  fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))
  assertScrollableStatusPanel(await screen.findByLabelText('零命中空态'))
  second.close()

  // 3) Running panel
  candidate = null
  latestAttempt = { attemptId: 'att-short-run', status: 'running' }
  const third = mount()
  assertScrollableStatusPanel(await screen.findByLabelText('接口捕获进度'))
  third.close()

  // 4) Loading panel
  latestAttempt = null
  currentReply = () => new Promise<Response>(() => {})
  const fourth = mount()
  assertScrollableStatusPanel(await screen.findByLabelText('接口配置加载中'))
  fourth.close()
})

it('单一历史种子支持显式复制为新候选与显式从空新建清单', async () => {
  slot = {
    ...slot,
    currentToken: 'uninitialized',
    legacySourceState: 'unique',
    legacySeed: {
      kind: 'manual_task',
      taskId: 'legacy-manual-1',
      seedToken: 'tok-unique-1',
      interfaceCount: 1,
      interfaceConfig: listing([manualItem]),
    },
  }
  const view = mount()
  const user = userEvent.setup()

  expect(await screen.findByText(/当前预览历史手工配置（任务 legacy-manual-1，共 1 个接口）/)).toBeVisible()
  await user.click(screen.getByRole('button', { name: /复制为新候选/ }))
  await waitFor(() => {
    expect(calls.some(call =>
      call.path === '/candidates' && call.method === 'POST' &&
      JSON.stringify(call.body.legacySource) === JSON.stringify({
        kind: 'manual_task',
        taskId: 'legacy-manual-1',
        expectedSeedToken: 'tok-unique-1',
      }),
    )).toBe(true)
  })
  view.close()

  const view2 = mount()
  await user.click(await screen.findByRole('button', { name: /从空新建清单/ }))
  await waitFor(() => {
    expect(calls.some(call =>
      call.path === '/candidates' && call.method === 'POST' &&
      Array.isArray(call.body.interfaceIds) && call.body.interfaceIds.length === 0 &&
      call.body.legacySource === undefined,
    )).toBe(true)
  })
  view2.close()
})

it('多历史来源分页列出精确身份，支持按契约显式复制、从空新建、显式基准捕获（先选模型）且禁用隐式重匹配', async () => {
  slot = {
    ...slot,
    currentToken: 'uninitialized',
    legacySourceState: 'ambiguous',
    autoCaptureBlockedReason: 'ambiguous_legacy_source',
    legacySeed: null,
  }
  legacySourcesReply = (page, pageSize) => ok({
    items: page === 1
      ? [
        { kind: 'manual_task', taskId: 'legacy-task-a', confirmationId: null, seedToken: 'seed-token-a', interfaceCount: 2 },
        { kind: 'confirmed_match', taskId: 'legacy-task-b', confirmationId: 'cf-legacy-b', seedToken: 'seed-token-b', interfaceCount: 3 },
      ]
      : [
        { kind: 'manual_task', taskId: 'legacy-task-c', confirmationId: null, seedToken: 'seed-token-c', interfaceCount: 1 },
      ],
    total: 21,
    page,
    pageSize,
  })
  const view = mount()
  const user = userEvent.setup()

  expect(await screen.findByText('检测到多份历史接口配置，请显式选择来源或新建清单')).toBeVisible()
  expect(await screen.findByText('任务 legacy-task-a')).toBeVisible()
  expect(screen.getByText('确认 cf-legacy-b')).toBeVisible()
  expect(screen.getByRole('button', { name: '重新匹配' })).toBeDisabled()

  // 先翻到第 2 页核对分页，再返回第 1 页发起显式来源捕获，随后验证显式复制
  await user.click(screen.getByTitle('2'))
  expect(await screen.findByText('任务 legacy-task-c')).toBeVisible()
  await user.click(screen.getByRole('button', { name: /复制为新候选/ }))
  await waitFor(() => {
    expect(calls.some(call =>
      call.path === '/candidates' && call.method === 'POST' &&
      JSON.stringify(call.body.legacySource) === JSON.stringify({
        kind: 'manual_task',
        taskId: 'legacy-task-c',
        expectedSeedToken: 'seed-token-c',
      }),
    )).toBe(true)
  })
  view.close()

  // 新开视图验证显式按确认身份发起捕获（强制先选模型）
  const viewCapture = mount()
  expect(await screen.findByText('确认 cf-legacy-b')).toBeVisible()
  chooseConnection.mockResolvedValueOnce('llm-explicit')
  const captureButtons = screen.getAllByRole('button', { name: /以此来源捕获/ })
  await user.click(captureButtons[1])
  await waitFor(() => expect(chooseConnection).toHaveBeenCalledWith(expect.objectContaining({ alwaysConfirm: true })))
  await waitFor(() => {
    expect(calls.some(call =>
      call.path === '/candidate-run' &&
      call.body.connectionId === 'llm-explicit' &&
      JSON.stringify(call.body.base) === JSON.stringify({
        kind: 'legacy',
        legacySource: { kind: 'confirmed_match', confirmationId: 'cf-legacy-b', expectedSeedToken: 'seed-token-b' },
      }),
    )).toBe(true)
  })
  viewCapture.close()
})

it('多历史来源复制令牌失配返回 409 concurrent_change 时展示明确提示', async () => {
  slot = {
    ...slot,
    currentToken: 'uninitialized',
    legacySourceState: 'ambiguous',
    autoCaptureBlockedReason: 'ambiguous_legacy_source',
  }
  legacySourcesReply = (page, pageSize) => ok({
    items: [{ kind: 'manual_task', taskId: 'legacy-task-a', confirmationId: null, seedToken: 'stale-tok', interfaceCount: 2 }],
    total: 1,
    page,
    pageSize,
  })
  createReply = () => ok({ reason: 'concurrent_change' }, 409)
  const view = mount()
  const user = userEvent.setup()

  await user.click(await screen.findByRole('button', { name: /复制为新候选/ }))
  expect(await screen.findByText('配置已被更新。已刷新最新版本，请复核后重试。')).toBeVisible()
  view.close()
})

it.each([
  { label: '统一写关闭', unifiedEnabled: false, writePerm: true, expected: /统一接口配置写入已关闭/ },
  { label: '只读权限', unifiedEnabled: true, writePerm: false, expected: /当前账号仅有只读权限/ },
])('多历史来源在 $label 时保持只读可读，不展示写按钮', async ({ unifiedEnabled, writePerm, expected }) => {
  allowWrite = writePerm
  allowExecute = writePerm
  allowReview = writePerm
  slot = {
    ...slot,
    currentToken: 'uninitialized',
    legacySourceState: 'ambiguous',
    autoCaptureBlockedReason: 'disabled',
    capabilities: { unifiedEnabled, matchEnabled: false },
  }
  legacySourcesReply = (page, pageSize) => ok({
    items: [{ kind: 'manual_task', taskId: 'legacy-ro', confirmationId: null, seedToken: 'tok-ro', interfaceCount: 2 }],
    total: 1,
    page,
    pageSize,
  })
  const view = mount()

  expect(await screen.findByText('任务 legacy-ro')).toBeVisible()
  expect(screen.getByText(expected)).toBeVisible()
  expect(screen.queryByRole('button', { name: /复制为新候选/ })).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: /从空新建清单/ })).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: /以此来源捕获/ })).not.toBeInTheDocument()
  view.close()
})

it('存在在途旧匹配时禁用自动捕获，并可按精确 legacyMatchRunId 只读查看旧匹配', async () => {
  slot = {
    ...slot,
    currentToken: 'uninitialized',
    active: true,
    legacyMatchRunId: 'legacy-run-9',
    legacySourceState: 'none',
    autoCaptureBlockedReason: 'stage_active',
  }
  legacyMatchRunReply = pathname => {
    expect(pathname).toBe('/v1/requirements/req/generation/api/interface-match/runs/legacy-run-9')
    return ok({
      run: {
        runId: 'legacy-run-9',
        previousRunId: null,
        attemptId: 'att-legacy-9',
        status: 'running',
        freshness: 'current',
        invalidations: [],
        repositories: [{ softwareRepositoryId: 'repo-1', name: '订单服务', status: 'complete' }],
      },
    })
  }
  const view = mount()
  const user = userEvent.setup()

  expect(await screen.findByText('存在在途历史接口匹配任务，自动捕获暂不可用，请等待任务完成')).toBeVisible()
  expect(screen.getByRole('button', { name: '旧匹配中…' })).toBeDisabled()
  await user.click(screen.getByRole('button', { name: '查看在途旧匹配' }))
  await waitFor(() => expect(screen.getByText('正在匹配接口')).toBeVisible())
  expect(screen.getByText('旧版场景匹配已切换为历史只读')).toBeVisible()
  view.close()
})

it('空槽重匹配在模型弹窗确认期间服务端变为多历史歧义时阻止隐式派发', async () => {
  slot = {
    ...slot,
    currentToken: 'uninitialized',
    legacySourceState: 'none',
    autoCaptureBlockedReason: null,
  }
  let releaseChoice!: (id: string) => void
  chooseConnection.mockImplementationOnce(() => new Promise<string>(resolve => { releaseChoice = resolve }))
  let currentCount = 0
  currentReply = () => {
    currentCount += 1
    if (currentCount === 1) return ok(slot)
    return ok({
      ...slot,
      legacySourceState: 'ambiguous',
      autoCaptureBlockedReason: 'ambiguous_legacy_source',
    })
  }
  const view = mount()
  const user = userEvent.setup()

  const actions = await screen.findByRole('region', { name: '阶段操作' })
  await user.click(await within(actions).findByRole('button', { name: '重新匹配' }))
  await waitFor(() => expect(releaseChoice).toBeTypeOf('function'))
  await act(async () => { releaseChoice('llm-race') })
  expect(await screen.findByText('存在多份历史接口配置，请先明确选择一份历史来源，或从空新建候选后再重新匹配。')).toBeVisible()
  expect(calls.some(call => call.path === '/candidate-run')).toBe(false)
  view.close()
})

it('多历史面板两份确认 A/B 时，查看确认 A 仅按精确 runId 读取且不会退化到 latest', async () => {
  const matchPaths: string[] = []
  slot = {
    ...slot,
    currentToken: 'uninitialized',
    legacySourceState: 'ambiguous',
    autoCaptureBlockedReason: 'ambiguous_legacy_source',
  }
  legacySourcesReply = (page, pageSize) => ok({
    items: [
      { kind: 'confirmed_match', taskId: 'task-a', confirmationId: 'cf-A', runId: 'run-A', seedToken: 'tok-A', interfaceCount: 2 },
      { kind: 'confirmed_match', taskId: 'task-b', confirmationId: 'cf-B', runId: 'run-B', seedToken: 'tok-B', interfaceCount: 1 },
    ],
    total: 2,
    page,
    pageSize,
  })
  legacyMatchRunReply = pathname => {
    matchPaths.push(pathname)
    return ok({
      run: {
        runId: 'run-A',
        previousRunId: null,
        attemptId: 'att-A',
        status: 'confirmed',
        freshness: 'current',
        invalidations: [],
        repositories: [{ softwareRepositoryId: 'repo-1', name: '订单服务', status: 'complete' }],
        candidateId: 'cand-A',
        candidateVersion: 'v1',
        coverageToken: null,
        draftRevision: 1,
        selections: {},
        repositoryReviews: {},
        eligibleScenarioIds: [],
        scenarios: [],
        actionMatches: [],
        catalog: [],
        evidence: [],
        coverageGaps: [],
        confirmation: {
          confirmationId: 'cf-A',
          extractionAttemptId: 'ext-A-1',
          scopeDigest: 'dig-A',
          latestExtractionAttempt: {
            attemptId: 'ext-A-failed',
            confirmationId: 'cf-A',
            status: 'failed',
            candidateId: null,
            errorMessage: 'A 提取失败',
          },
        },
      },
    })
  }
  const view = mount()
  const user = userEvent.setup()

  expect(await screen.findByText('确认 cf-A')).toBeVisible()
  const rowA = screen.getByText('确认 cf-A').closest('li') as HTMLElement
  await user.click(within(rowA).getByRole('button', { name: /查看历史匹配/ }))
  await waitFor(() => expect(screen.getByRole('button', { name: '重试原范围配置提取' })).toBeVisible())
  expect(matchPaths).toEqual(['/v1/requirements/req/generation/api/interface-match/runs/run-A'])
  view.close()
})

it('仅有失败旧匹配且无 legacySeed/legacyMatchRunId 时，侧栏仍提供历史匹配入口并锁定精确 runId', async () => {
  const matchPaths: string[] = []
  slot = {
    ...slot,
    currentToken: 'uninitialized',
    legacySourceState: 'none',
    legacyMatchRunId: null,
    legacySeed: null,
  }
  legacyMatchRunReply = pathname => {
    matchPaths.push(pathname)
    return ok({
      run: {
        runId: 'run-failed-only',
        previousRunId: null,
        attemptId: 'att-fail',
        status: 'failed',
        freshness: 'current',
        failureReason: 'repo_query_failed',
        invalidations: [],
        repositories: [],
      },
    })
  }
  const view = mount()
  const user = userEvent.setup()

  const infoCard = await screen.findByRole('region', { name: '来源与说明' })
  await user.click(within(infoCard).getByRole('button', { name: '查看历史匹配' }))
  await waitFor(() => expect(screen.getByText('所有有效软件仓库的接口查询均失败。')).toBeVisible())
  await user.click(screen.getByRole('button', { name: '刷新状态' }))
  await waitFor(() => expect(matchPaths).toEqual([
    '/v1/requirements/req/generation/api/interface-match/runs/latest',
    '/v1/requirements/req/generation/api/interface-match/runs/run-failed-only',
  ]))
  view.close()
})

it('已采用状态下从历史来源面板显式捕获可成功派发，且打开模型弹窗期间令牌变更时阻止提交', async () => {
  slot = {
    ...slot,
    currentToken: 'adopted-tok',
    candidateId: 'version-1',
    legacySourceState: 'unique',
    interfaceConfig: listing([autoWithEvidence]),
  }
  let currentLegacyToken = 'seed-tok-v1'
  legacySourcesReply = (page, pageSize) => ok({
    items: [
      { kind: 'confirmed_match', taskId: 'task-leg', confirmationId: 'cf-leg', runId: 'run-leg', seedToken: currentLegacyToken, interfaceCount: 2 },
    ],
    total: 1,
    page,
    pageSize,
  })
  const view = mount()
  const user = userEvent.setup()

  // Case 1: Adopted state + fresh token -> succeeds
  adoptedCandidates.set('version-1', makeCandidate([autoWithEvidence], 'version-1'))
  const infoCard = await screen.findByRole('region', { name: '来源与说明' })
  await user.click(await within(infoCard).findByRole('button', { name: '查看历史来源' }))
  const modal = (await screen.findByText('确认 cf-leg')).closest('.ant-modal') as HTMLElement
  chooseConnection.mockResolvedValueOnce('llm-adopted-legacy')
  await user.click(within(modal).getByRole('button', { name: /以此来源捕获/ }))
  await waitFor(() => expect(calls.some(call =>
    call.path === '/candidate-run' &&
    call.body.connectionId === 'llm-adopted-legacy' &&
    JSON.stringify(call.body.base) === JSON.stringify({
      kind: 'legacy',
      legacySource: { kind: 'confirmed_match', confirmationId: 'cf-leg', expectedSeedToken: 'seed-tok-v1' },
    }),
  )).toBe(true))
  view.close()

  // Case 2: Token changes while model picker is open -> aborted without POST
  calls.length = 0
  attempt = null
  let releaseChoice!: (id: string) => void
  chooseConnection.mockImplementationOnce(() => new Promise<string>(resolve => { releaseChoice = resolve }))
  const view2 = mount()
  const infoCard2 = await screen.findByRole('region', { name: '来源与说明' })
  await user.click(await within(infoCard2).findByRole('button', { name: '查看历史来源' }))
  const modal2 = (await screen.findByText('确认 cf-leg')).closest('.ant-modal') as HTMLElement
  await user.click(within(modal2).getByRole('button', { name: /以此来源捕获/ }))
  await waitFor(() => expect(releaseChoice).toBeTypeOf('function'))
  currentLegacyToken = 'seed-tok-v2-changed'
  await act(async () => { releaseChoice('llm-adopted-legacy') })
  expect(await screen.findByText('所选历史来源或令牌已变化，请刷新后复核重试。')).toBeVisible()
  expect(calls.some(call => call.path === '/candidate-run')).toBe(false)
  view2.close()
})

it('202 捕获回执 requestId 不匹配或缺少 attemptId 时保留原 UUID 并允许按原请求重放', async () => {
  slot = {
    ...slot,
    currentToken: 'adopted-tok',
    candidateId: 'version-1',
    interfaceConfig: listing([autoWithEvidence]),
  }
  let runCalls = 0
  candidateRunReply = body => {
    runCalls += 1
    if (runCalls === 1) return ok({ requestId: 'wrong-request-id', attemptId: 'att-wrong', status: 'queued', replayed: false }, 202)
    return ok({ requestId: body.requestId, attemptId: 'att-real-1', status: 'queued', replayed: true }, 202)
  }
  adoptedCandidates.set('version-1', makeCandidate([autoWithEvidence], 'version-1'))
  const view = mount()
  const user = userEvent.setup()

  const actions = await screen.findByRole('region', { name: '阶段操作' })
  await user.click(await within(actions).findByRole('button', { name: '重新匹配' }))
  expect(await screen.findByText('上次请求的结果尚未确认')).toBeVisible()
  const firstRun = calls.find(call => call.path === '/candidate-run')
  expect(firstRun).toBeDefined()

  await user.click(screen.getByRole('button', { name: '重试上次请求' }))
  await waitFor(() => expect(calls.filter(call => call.path === '/candidate-run')).toHaveLength(2))
  const runRequests = calls.filter(call => call.path === '/candidate-run')
  expect(runRequests[1].body.requestId).toBe(runRequests[0].body.requestId)
  expect(runRequests[1].body.base).toEqual(runRequests[0].body.base)
  view.close()
})

it('断线后统一写开关关闭但仍有项目写权限时，禁止新写但允许按原 UUID 重放已提交的空建回执', async () => {
  slot = {
    ...slot,
    currentToken: 'uninitialized',
    legacySourceState: 'none',
    capabilities: { unifiedEnabled: true, matchEnabled: true },
  }
  let createCalls = 0
  createReply = () => {
    createCalls += 1
    if (createCalls === 1) {
      slot = { ...slot, capabilities: { unifiedEnabled: false, matchEnabled: false }, autoCaptureBlockedReason: 'disabled' }
      return ok({ message: 'gateway timeout' }, 502)
    }
    candidate = makeCandidate([], 'version-2')
    return ok(savedReceipt(candidate, true), 201)
  }
  const view = mount()
  const user = userEvent.setup()

  await user.click(await screen.findByRole('button', { name: '从空新建清单' }))
  expect(await screen.findByText('上次请求的结果尚未确认')).toBeVisible()
  // New writes are blocked once unifiedEnabled becomes false
  expect(screen.queryByRole('button', { name: /从接口库手动添加/ })).not.toBeInTheDocument()
  // Already-submitted create replay stays enabled with same UUID + original body
  const replayBtn = screen.getByRole('button', { name: '重试上次请求' })
  expect(replayBtn).toBeEnabled()
  await user.click(replayBtn)

  await waitFor(() => expect(calls.filter(call => call.path === '/candidates' && call.method === 'POST')).toHaveLength(2))
  const createRequests = calls.filter(call => call.path === '/candidates' && call.method === 'POST')
  expect(createRequests[1].body).toEqual(createRequests[0].body)
  expect(createRequests[1].body.interfaceIds).toEqual([])
  // Manual empty candidate is distinct from automatic zero-hit
  expect(await screen.findByText('当前接口清单为空')).toBeVisible()
  expect(screen.queryByText('本次自动捕获未命中关联接口（0 命中）')).not.toBeInTheDocument()
  view.close()
})

it('409 stage_active 返回他人尝试 B 时仅跟踪占用，B 完成后不自动切到 B 候选也不丢失当前选择；自身合法 202 才切换', async () => {
  candidate = makeCandidate([autoWithEvidence], 'version-2')
  extraCandidate = makeCandidate([manualItem], 'candidate-b')
  let externalState: InterfaceConfigAttempt = { attemptId: 'att-external-b', status: 'running', candidateId: null }
  let runStep = 0
  candidateRunReply = body => {
    runStep += 1
    if (runStep === 1) return ok({ reason: 'stage_active', attemptId: 'att-external-b' }, 409)
    return ok({ requestId: body.requestId, attemptId: 'att-own-a', status: 'queued', replayed: false }, 202)
  }
  attemptReply = id => {
    if (id === 'att-external-b') return ok({ attempt: externalState })
    if (id === 'att-own-a') return ok({ attempt: { attemptId: 'att-own-a', status: 'succeeded', candidateId: 'candidate-b' } })
    return ok({ attempt: null })
  }

  const view = mount()
  const user = userEvent.setup()

  // User selects version-2 and triggers rematch -> receives 409 stage_active with external attempt B
  await user.click(await screen.findByRole('button', { name: /候选 version-/ }))
  expect(await screen.findByText('创建采集任务')).toBeVisible()
  const actions = screen.getByRole('region', { name: '阶段操作' })
  await user.click(within(actions).getByRole('button', { name: '重新匹配' }))
  expect(await screen.findByText('正在从关联接口库捕获需求接口…')).toBeVisible()

  // External attempt B finishes with candidate-b -> must NOT switch away from version-2 and clears stale stage_active waiting banner
  externalState = { attemptId: 'att-external-b', status: 'succeeded', candidateId: 'candidate-b' }
  latestAttempt = externalState
  await user.click(screen.getByRole('button', { name: '刷新状态' }))
  expect(await screen.findByText('创建采集任务')).toBeVisible()
  expect(screen.queryByText('推送心跳超时告警回调')).not.toBeInTheDocument()
  expect(screen.queryByText('已有匹配在运行，等待本次运行完成即可。')).not.toBeInTheDocument()

  // Now own request receives genuine 202 for att-own-a -> switches to candidate-b when succeeded
  await user.click(within(actions).getByRole('button', { name: '重新匹配' }))
  expect(await screen.findByText('推送心跳超时告警回调')).toBeVisible()
  view.close()
})

it('按候选精确 emptyFromCapture 区分真实零命中 A（即使最新捕获 B 已完成）、原地清空与缺字段安全空态', async () => {
  // 1) Genuine zero-hit candidate A (emptyFromCapture: true) reopened AFTER newer capture B succeeded
  candidate = { ...makeCandidate([], 'version-2'), emptyFromCapture: true }
  extraCandidate = { ...makeCandidate([autoWithEvidence], 'candidate-b'), emptyFromCapture: false }
  attempt = { attemptId: 'att-b', status: 'succeeded', candidateId: 'candidate-b' }

  const view = mount()
  const user = userEvent.setup()
  await user.click(await screen.findByRole('button', { name: /候选 version-/ }))
  expect(await screen.findByText('本次自动捕获未命中关联接口（0 命中）')).toBeVisible()
  view.close()

  // 2) In-place PATCH emptying a succeeded candidate -> must NOT claim automatic zero-hit
  candidate = { ...makeCandidate([manualItem], 'version-2'), emptyFromCapture: false }
  extraCandidate = null
  attempt = { attemptId: 'att-v2', status: 'succeeded', candidateId: 'version-2' }
  const view2 = mount()
  await user.click(await screen.findByRole('button', { name: /候选 version-/ }))
  expect(await screen.findByText('推送心跳超时告警回调')).toBeVisible()
  await user.click(screen.getByRole('button', { name: '移出接口 推送心跳超时告警回调' }))
  const confirmModal = (await screen.findByText('移出当前接口配置？')).closest('.ant-modal') as HTMLElement
  await user.click(within(confirmModal).getByRole('button', { name: '确认移出' }))
  expect(await screen.findByText('当前接口清单为空')).toBeVisible()
  expect(screen.queryByText('本次自动捕获未命中关联接口（0 命中）')).not.toBeInTheDocument()
  view2.close()

  // 3) Missing emptyFromCapture field (e.g. excluded-hit filtered empty or legacy unprovable) -> neutral empty list without zero-hit or false manual attribution
  candidate = makeCandidate([], 'version-2')
  delete (candidate as Partial<InterfaceConfigCandidate>).emptyFromCapture
  attempt = { attemptId: 'att-v2', status: 'succeeded', candidateId: 'version-2' }
  const view3 = mount()
  await user.click(await screen.findByRole('button', { name: /候选 version-/ }))
  const neutralRegion = await screen.findByLabelText('空白接口清单')
  expect(within(neutralRegion).getByText('当前接口清单为空')).toBeVisible()
  expect(screen.queryByText(/零命中/)).not.toBeInTheDocument()
  expect(screen.queryByText(/手工创建/)).not.toBeInTheDocument()
  view3.close()
})

it('采用提交断线后统一写开关关闭但仍具 review 权限时，禁止新采用但允许同 UUID 原请求体重放采用回执并打开续跑提取', async () => {
  candidate = makeCandidate([autoWithEvidence], 'version-2')
  let adoptCalls = 0
  adoptReply = body => {
    adoptCalls += 1
    if (adoptCalls === 1) {
      slot = { ...slot, capabilities: { unifiedEnabled: false, matchEnabled: false }, autoCaptureBlockedReason: 'disabled' }
      return ok({ message: 'gateway timeout' }, 502)
    }
    slot = { ...slot, candidateId: 'version-2', currentToken: 'adopted-replayed', interfaceConfig: candidate?.interfaceConfig }
    continuation = { candidateId: 'version-2', snapshotId: 'snapshot-version-2', contentToken: 'adopted-replayed', attemptId: 'extract-replayed' }
    return ok({
      candidateId: 'version-2',
      contentToken: 'adopted-replayed',
      replayed: true,
      continuationAttemptId: body.continueAfter ? 'extract-replayed' : null,
    })
  }

  const view = mount()
  const user = userEvent.setup()
  await user.click(await screen.findByRole('button', { name: /候选 version-/ }))
  await user.click(await screen.findByRole('button', { name: /采用并生成接口用例/ }))
  expect(await screen.findByText('上次请求的结果尚未确认')).toBeVisible()

  // New adoption button is hidden once unifiedEnabled becomes false
  expect(screen.queryByRole('button', { name: /采用并生成接口用例/ })).not.toBeInTheDocument()
  // Replay button remains enabled because user retains review permission
  const replayBtn = screen.getByRole('button', { name: '重试上次请求' })
  expect(replayBtn).toBeEnabled()
  await user.click(replayBtn)

  await waitFor(() => expect(calls.filter(c => c.path === '/adoption' && c.method === 'POST')).toHaveLength(2))
  const adoptPosts = calls.filter(c => c.path === '/adoption' && c.method === 'POST')
  expect(adoptPosts[1].body).toEqual(adoptPosts[0].body)
  expect(adoptPosts[1].body).toMatchObject({
    action: 'adopt',
    candidateId: 'version-2',
    expectedCurrentToken: 'slot-token',
    expectedCandidateToken: 'token-version-2',
    expectedAttemptId: 'attempt-version-2',
    continueAfter: true,
  })
  await waitFor(() => expect(onOpenExtraction).toHaveBeenCalledWith({
    attemptId: 'extract-replayed',
    confirmationId: null,
    configCandidateId: 'version-2',
    configSnapshotId: 'snapshot-version-2',
    currentToken: 'adopted-replayed',
  }))
  view.close()
})

it('同一挂载已有终态自有尝试 X 后，再提交 A 收 409/B 且 latest 滞后时仍精确跟踪 B、不误判旧匹配、结束后清等待提示并保留原选择', async () => {
  candidate = makeCandidate([autoWithEvidence], 'version-2')
  extraCandidate = makeCandidate([manualItem], 'candidate-b')
  let externalB: InterfaceConfigAttempt = { attemptId: 'att-external-b', status: 'running', candidateId: null }
  let step = 0
  candidateRunReply = body => {
    step += 1
    if (step === 1) {
      attempt = { attemptId: 'att-own-x', status: 'succeeded', candidateId: 'version-2' }
      return ok({ requestId: body.requestId, attemptId: 'att-own-x', status: 'queued', replayed: false }, 202)
    }
    slot = { ...slot, active: true }
    return ok({ reason: 'stage_active', attemptId: 'att-external-b' }, 409)
  }
  attemptReply = id => {
    if (id === 'att-own-x') return ok({ attempt: { attemptId: 'att-own-x', status: 'succeeded', candidateId: 'version-2' } })
    if (id === 'att-external-b') return ok({ attempt: externalB })
    return ok({ attempt: null })
  }

  const view = mount()
  const user = userEvent.setup()

  // 1) Own attempt X runs and succeeds in the same mount
  const actions = await screen.findByRole('region', { name: '阶段操作' })
  await user.click(await within(actions).findByRole('button', { name: '重新匹配' }))
  expect(await screen.findByText('创建采集任务')).toBeVisible()

  // 2) Keep latest stale on att-own-x while next rematch A receives 409 stage_active for external B
  latestAttempt = { attemptId: 'att-own-x', status: 'succeeded', candidateId: 'version-2' }
  await user.click(within(actions).getByRole('button', { name: '重新匹配' }))
  // Must poll exact /attempts/att-external-b despite terminal targetAttempt=att-own-x and stale latest
  expect(await screen.findByText('正在从关联接口库捕获需求接口…')).toBeVisible()
  expect(calls.some(c => c.path === '/attempts/att-external-b')).toBe(true)
  expect(screen.queryByText(/存在在途历史接口匹配任务/)).not.toBeInTheDocument()
  expect(within(actions).getByRole('button', { name: /匹配中…/ })).toBeDisabled()

  // 3) External B finishes -> clears stale stage_active waiting banner, keeps version-2, does NOT switch to candidate-b
  slot = { ...slot, active: false }
  externalB = { attemptId: 'att-external-b', status: 'succeeded', candidateId: 'candidate-b' }
  await user.click(screen.getByRole('button', { name: '刷新状态' }))
  expect(await screen.findByText('创建采集任务')).toBeVisible()
  expect(screen.queryByText('推送心跳超时告警回调')).not.toBeInTheDocument()
  expect(screen.queryByText('已有匹配在运行，等待本次运行完成即可。')).not.toBeInTheDocument()
  expect(await within(actions).findByRole('button', { name: '重新匹配' })).toBeEnabled()
  view.close()
})

it('409/B 精确读取瞬时失败时不把统一 B 误判为旧匹配，侧栏展示错误重试并能恢复跟踪至完成', async () => {
  candidate = makeCandidate([autoWithEvidence], 'version-2')
  extraCandidate = makeCandidate([manualItem], 'candidate-b')
  let failExternal = true
  let externalB: InterfaceConfigAttempt = { attemptId: 'att-external-b', status: 'running', candidateId: null }
  let step = 0
  candidateRunReply = body => {
    step += 1
    if (step === 1) {
      attempt = { attemptId: 'att-own-x', status: 'succeeded', candidateId: 'version-2' }
      return ok({ requestId: body.requestId, attemptId: 'att-own-x', status: 'queued', replayed: false }, 202)
    }
    slot = { ...slot, active: true }
    return ok({ reason: 'stage_active', attemptId: 'att-external-b' }, 409)
  }
  attemptReply = id => {
    if (id === 'att-own-x') return ok({ attempt: { attemptId: 'att-own-x', status: 'succeeded', candidateId: 'version-2' } })
    if (id === 'att-external-b') {
      return failExternal
        ? new Response(JSON.stringify({ code: 500, message: 'temporary error' }), { status: 500 })
        : ok({ attempt: externalB })
    }
    return ok({ attempt: null })
  }

  const view = mount()
  const user = userEvent.setup()

  const actions = await screen.findByRole('region', { name: '阶段操作' })
  await user.click(await within(actions).findByRole('button', { name: '重新匹配' }))
  expect(await screen.findByText('创建采集任务')).toBeVisible()

  latestAttempt = { attemptId: 'att-own-x', status: 'succeeded', candidateId: 'version-2' }
  await user.click(within(actions).getByRole('button', { name: '重新匹配' }))

  expect(await screen.findByText('候选或运行记录读取失败')).toBeVisible()
  expect(screen.queryByText(/存在在途历史接口匹配任务/)).not.toBeInTheDocument()
  expect(screen.queryByText('旧匹配运行中')).not.toBeInTheDocument()
  expect(within(actions).getByRole('button', { name: '重新匹配' })).toBeDisabled()

  failExternal = false
  slot = { ...slot, active: false }
  externalB = { attemptId: 'att-external-b', status: 'succeeded', candidateId: 'candidate-b' }
  await user.click(screen.getByRole('button', { name: '重试读取' }))

  expect(await within(actions).findByRole('button', { name: '重新匹配' })).toBeEnabled()
  expect(screen.queryByText('候选或运行记录读取失败')).not.toBeInTheDocument()
  expect(screen.getByText('创建采集任务')).toBeVisible()
  expect(screen.queryByText('推送心跳超时告警回调')).not.toBeInTheDocument()
  view.close()
})
