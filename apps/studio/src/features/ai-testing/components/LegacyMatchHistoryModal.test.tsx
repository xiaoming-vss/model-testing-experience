import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { TestThemeProvider } from '@/test/TestThemeProvider'
import { PaneActiveContext } from '@/shared/ui/paneActivity'
import { matchBase, matchRun } from './apiInterfaceMatch.fixture'
import { LegacyMatchHistoryModal } from './LegacyMatchHistoryModal'

const can = vi.fn((action: string) => Boolean(action))
vi.mock('@/domain/projects/hooks/useProjectAccess', () => ({
  useProjectAccess: () => ({ can }),
}))

const ok = (data: unknown, status = 200) =>
  new Response(JSON.stringify({ code: status < 400 ? 0 : status, message: status < 400 ? 'ok' : '操作失败', data }), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })

const clients: QueryClient[] = []
afterEach(() => {
  cleanup()
  clients.splice(0).forEach(client => client.clear())
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

beforeEach(() => {
  can.mockImplementation(() => true)
})

function mount(
  props: Partial<Parameters<typeof LegacyMatchHistoryModal>[0]> = {},
  client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } }),
) {
  clients.push(client)
  const onOpenExtraction = vi.fn()
  const chooseConnection = vi.fn(async () => 'llm-mine')
  render(
    <TestThemeProvider>
      <QueryClientProvider client={client}>
        <PaneActiveContext.Provider value={true}>
          <LegacyMatchHistoryModal
            open
            projectId="project-1"
            requirementId="req"
            actorId="actor-1"
            chooseConnection={chooseConnection}
            onClose={vi.fn()}
            onOpenExtraction={onOpenExtraction}
            {...props}
          />
        </PaneActiveContext.Provider>
      </QueryClientProvider>
    </TestThemeProvider>,
  )
  return { client, onOpenExtraction, chooseConnection }
}

it('按精确 runId 只读展示未确认历史运行，不提供任何启动、选集、刷新或新确认操作', async () => {
  const fetcher = vi.fn(async (input: string) => {
    expect(input).toBe(`${matchBase}/runs/run-exact`)
    return ok({ run: matchRun({ runId: 'run-exact', status: 'awaiting_confirmation' }) })
  })
  vi.stubGlobal('fetch', fetcher)

  mount({ runId: 'run-exact' })

  await waitFor(() => expect(screen.getByText('待确认（历史只读）')).toBeVisible())
  expect(screen.getByText('旧版场景匹配已切换为历史只读')).toBeVisible()
  expect(screen.getAllByText('创建订单').length).toBeGreaterThan(0)
  // Reuses shared generation-chain-modal shell with single top-right close control (no duplicate footer close button)
  expect(document.querySelector('.generation-chain-modal')).not.toBeNull()
  expect(screen.queryByRole('button', { name: '关闭' })).not.toBeInTheDocument()
  for (const label of ['开始匹配', '重试匹配', '刷新匹配', '确认并提取配置', '从接口库补选', '手动选择接口', '取消选择', '重试原范围配置提取']) {
    expect(screen.queryByRole('button', { name: label })).not.toBeInTheDocument()
  }
})

it('已确认历史匹配在最近提取失败时仅允许原范围重试，网络不确定后按同 UUID 重放', async () => {
  const requests: { url: string; body: Record<string, unknown> }[] = []
  let retryCalls = 0
  const confirmed = matchRun({
    status: 'confirmed',
    confirmation: {
      confirmationId: 'cf-1',
      extractionAttemptId: 'extract-first',
      scopeDigest: 'digest-1',
      latestExtractionAttempt: {
        attemptId: 'extract-failed',
        confirmationId: 'cf-1',
        status: 'failed',
        candidateId: null,
        errorMessage: '模型超时',
      },
    },
  })

  vi.stubGlobal('fetch', vi.fn(async (input: string, init?: RequestInit) => {
    if (input === `${matchBase}/runs/latest`) return ok({ run: confirmed })
    if (input === `${matchBase}/confirmations/cf-1/retry-extraction`) {
      const body = JSON.parse(String(init?.body ?? '{}')) as Record<string, unknown>
      requests.push({ url: input, body })
      retryCalls += 1
      if (retryCalls === 1) throw new TypeError('network lost')
      return ok({
        requirementId: 'req',
        requestId: body.requestId,
        runId: confirmed.runId,
        candidateId: confirmed.candidateId,
        confirmationId: 'cf-1',
        extractionAttemptId: 'extract-retry-2',
        status: 'extract_queued',
        replayed: true,
      }, 202)
    }
    throw new Error(`Unexpected ${input}`)
  }))

  const { onOpenExtraction, chooseConnection } = mount()
  const user = userEvent.setup()

  const retryButton = await screen.findByRole('button', { name: '重试原范围配置提取' })
  await user.click(retryButton)
  await waitFor(() => expect(chooseConnection).toHaveBeenCalledWith({ alwaysConfirm: true }))
  expect(await screen.findByRole('button', { name: '重试上次请求' })).toBeVisible()

  await user.click(screen.getByRole('button', { name: '重试上次请求' }))
  await waitFor(() => expect(onOpenExtraction).toHaveBeenCalledWith({
    attemptId: 'extract-retry-2',
    confirmationId: 'cf-1',
  }))
  expect(requests).toHaveLength(2)
  expect(requests[0].body).toMatchObject({ connectionId: 'llm-mine', failedAttemptId: 'extract-failed' })
  expect(requests[1].body.requestId).toBe(requests[0].body.requestId)
})

it('选定确认 A 时仅按精确 runId 读取并校验确认 ID，不退化到 latest 或误操作确认 B', async () => {
  const requests: { url: string; body?: Record<string, unknown> }[] = []
  const runA = matchRun({
    runId: 'run-A',
    candidateId: 'cand-A',
    status: 'confirmed',
    confirmation: {
      confirmationId: 'cf-A',
      extractionAttemptId: 'ext-A-1',
      scopeDigest: 'digest-A',
      latestExtractionAttempt: {
        attemptId: 'ext-A-failed',
        confirmationId: 'cf-A',
        status: 'failed',
        candidateId: null,
        errorMessage: 'A 提取失败',
      },
    },
  })
  vi.stubGlobal('fetch', vi.fn(async (input: string, init?: RequestInit) => {
    requests.push({ url: input, body: init?.body ? JSON.parse(String(init.body)) as Record<string, unknown> : undefined })
    if (input === `${matchBase}/runs/run-A`) return ok({ run: runA })
    if (input === `${matchBase}/confirmations/cf-A/retry-extraction`) {
      const body = JSON.parse(String(init?.body ?? '{}')) as Record<string, unknown>
      return ok({
        requirementId: 'req',
        requestId: body.requestId,
        runId: 'run-A',
        candidateId: 'cand-A',
        confirmationId: 'cf-A',
        extractionAttemptId: 'ext-A-retry-2',
        status: 'extract_queued',
        replayed: false,
      }, 202)
    }
    throw new Error(`Unexpected ${input}`)
  }))

  const { onOpenExtraction } = mount({ runId: 'run-A', expectedConfirmationId: 'cf-A' })
  const user = userEvent.setup()

  const retryButton = await screen.findByRole('button', { name: '重试原范围配置提取' })
  await user.click(retryButton)
  await waitFor(() => expect(onOpenExtraction).toHaveBeenCalledWith({
    attemptId: 'ext-A-retry-2',
    confirmationId: 'cf-A',
  }))
  expect(requests.map(r => r.url)).not.toContain(`${matchBase}/runs/latest`)
  expect(requests.some(r => r.url === `${matchBase}/runs/run-A`)).toBe(true)
  expect(requests.some(r => r.url === `${matchBase}/confirmations/cf-A/retry-extraction`)).toBe(true)
})

it('缺少精确 runId 或返回确认 ID 与所选确认不一致时，禁止读取 latest 或展示/重试另一确认的提取', async () => {
  const fetcher = vi.fn(async () => ok({
    run: matchRun({
      runId: 'run-B',
      status: 'confirmed',
      confirmation: {
        confirmationId: 'cf-B',
        extractionAttemptId: 'ext-B-1',
        scopeDigest: 'digest-B',
        latestExtractionAttempt: {
          attemptId: 'ext-B-failed',
          confirmationId: 'cf-B',
          status: 'failed',
          candidateId: null,
          errorMessage: 'B 失败',
        },
      },
    }),
  }))
  vi.stubGlobal('fetch', fetcher)

  // Missing runId -> fail closed, never calls latest
  mount({ expectedConfirmationId: 'cf-A' })
  await waitFor(() => expect(screen.getByText(/无法定位所选历史确认 cf-A 的运行记录/)).toBeVisible())
  expect(fetcher).not.toHaveBeenCalled()
  expect(screen.queryByRole('button', { name: '查看接口配置提取' })).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: '重试原范围配置提取' })).not.toBeInTheDocument()
  cleanup()

  // Mismatched confirmationId on exact runId -> blocks B's extraction & retry
  mount({ runId: 'run-B', expectedConfirmationId: 'cf-A' })
  await waitFor(() => expect(screen.getByText(/与所选确认 cf-A 不一致/)).toBeVisible())
  expect(screen.queryByRole('button', { name: '查看接口配置提取' })).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: '重试原范围配置提取' })).not.toBeInTheDocument()
})

it('通用历史入口通过 latest 发现失败旧匹配并锁定精确 runId，且草稿只读展示冻结摘引、动作评估与缺口', async () => {
  const urls: string[] = []
  const failedRun = {
    runId: 'run-failed-only',
    previousRunId: null,
    attemptId: 'att-failed-only',
    status: 'failed' as const,
    freshness: 'current' as const,
    failureReason: 'repo_query_failed',
    invalidations: [],
    repositories: [{ softwareRepositoryId: 'repo-1', name: '订单服务', status: 'failed' as const }],
  }
  vi.stubGlobal('fetch', vi.fn(async (input: string) => {
    urls.push(input)
    return ok({ run: failedRun })
  }))

  mount()
  const user = userEvent.setup()
  await waitFor(() => expect(screen.getByText('所有有效软件仓库的接口查询均失败。')).toBeVisible())
  // Subsequent refresh uses locked exact runId instead of latest
  await user.click(screen.getByRole('button', { name: '刷新状态' }))
  await waitFor(() => expect(urls).toEqual([`${matchBase}/runs/latest`, `${matchBase}/runs/run-failed-only`]))
  cleanup()

  // Read-only awaiting_confirmation draft renders frozen evidence, action-level assessments, and coverage gaps
  const draftWithDetails = matchRun({
    runId: 'run-draft-readonly',
    status: 'awaiting_confirmation',
  })
  vi.stubGlobal('fetch', vi.fn(async () => ok({ run: draftWithDetails })))
  mount({ runId: 'run-draft-readonly' })
  await waitFor(() => expect(screen.getByText('待确认（历史只读）')).toBeVisible())
  expect(screen.getAllByText('冻结材料摘引（1）').length).toBeGreaterThan(0)
  expect(screen.getByText('动作评估（1）')).toBeInTheDocument()
  expect(screen.getByText('覆盖缺口（1）')).toBeInTheDocument()
  expect(screen.getAllByText(/使用 POST \/v1\/orders 创建待支付订单/).length).toBeGreaterThan(0)
  expect(screen.getByText(/响应含订单标识/)).toBeInTheDocument()
  expect(screen.getByText(/创建结果的订单 ID 需传入取消请求/)).toBeInTheDocument()
})

it('收到 409 extraction_superseded 或 api_interface_match_disabled 时展示对应提示且不重放', async () => {
  const confirmed = matchRun({
    status: 'confirmed',
    confirmation: {
      confirmationId: 'cf-1',
      extractionAttemptId: 'extract-first',
      scopeDigest: 'digest',
      latestExtractionAttempt: {
        attemptId: 'extract-failed',
        confirmationId: 'cf-1',
        status: 'canceled',
        candidateId: null,
        errorMessage: '已取消',
      },
    },
  })
  vi.stubGlobal('fetch', vi.fn(async (input: string) => {
    if (input === `${matchBase}/runs/latest`) return ok({ run: confirmed })
    return ok({ reason: 'api_interface_match_disabled', capability: 'api_match_context/1.0' }, 409)
  }))

  mount()
  const user = userEvent.setup()
  await user.click(await screen.findByRole('button', { name: '重试原范围配置提取' }))
  expect(await screen.findByText(/历史确认的提取恢复暂未启用/)).toBeVisible()
  expect(screen.queryByRole('button', { name: '重试上次请求' })).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: '重试原范围配置提取' })).not.toBeInTheDocument()
})
