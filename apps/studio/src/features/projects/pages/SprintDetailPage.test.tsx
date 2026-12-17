import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, expect, it, vi } from 'vitest'
import { SprintDetailPage } from './SprintDetailPage'
import { message } from '@/shared/utils/feedback'

vi.mock('@/shared/utils/feedback', () => ({ message: { success: vi.fn(), error: vi.fn(), warning: vi.fn() } }))

afterEach(() => { cleanup(); vi.restoreAllMocks() })

it('拒绝使用路径中其他项目的权限展示迭代', async () => {
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
    const path = String(input)
    const data = path.endsWith('/sprints/sprint-b')
      ? { sprintId: 'sprint-b', projectId: 'project-b', name: '另一个项目的迭代', status: 'running' }
      : path.endsWith('/projects/project-a')
        ? { projectId: 'project-a', name: '项目A', permissions: ['read', 'manage', 'execute'] }
        : { items: [], total: 0 }
    return new Response(JSON.stringify({ code: 0, message: 'ok', data }))
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={client}><MemoryRouter initialEntries={['/projects/project-a/sprints/sprint-b']}>
    <Routes><Route path="/projects/:projectId/sprints/:sprintId" element={<SprintDetailPage />} /></Routes>
  </MemoryRouter></QueryClientProvider>)
  expect(await screen.findByText('迭代所属项目与访问路径不一致')).toBeInTheDocument()
  expect(screen.queryByText('另一个项目的迭代')).not.toBeInTheDocument()
})


it('缺陷未采集时仍可更新本地统计', async () => {
  const local = { total: 12, executed: 10, pending: 2, success: 9, failed: 1 }
  const snapshot = { snapshotDate: '2026-09-24', function: local, bug: null, bugs: [] }
  const updatedSnapshot = { ...snapshot, bug: { total: 4, resolved: 1, closed: 1, unresolved: 2, fatal: 1, serious: 1, normal: 1, suggestion: 1 } }
  let refreshed = false
  const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    if (init?.method === 'PUT') refreshed = true
    const path = String(input)
    const data = path.endsWith('/sprints/s1')
      ? { sprintId: 's1', projectId: 'p1', name: '当前迭代', status: 'completed' }
      : path.endsWith('/projects/p1')
        ? { projectId: 'p1', name: '项目', permissions: ['read', 'manage', 'execute', 'write'] }
          : path.includes('/daily-metrics/') ? (refreshed ? updatedSnapshot : snapshot)
          : path.includes('/daily-metrics?') ? { items: [refreshed ? updatedSnapshot : snapshot], total: 1 }
            : { items: [], total: 0 }
    return new Response(JSON.stringify({ code: 0, message: 'ok', data }))
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={client}><MemoryRouter initialEntries={['/projects/p1/sprints/s1']}>
    <Routes><Route path="/projects/:projectId/sprints/:sprintId" element={<SprintDetailPage />} /></Routes>
  </MemoryRouter></QueryClientProvider>)
  expect(await screen.findByText('总用例 12')).toBeInTheDocument()
  const rates = screen.getAllByText('90%')
  expect(rates).toHaveLength(3)
  for (const rate of rates) expect(rate).toHaveClass('text-[var(--srf-text)]')
  expect(screen.getByText('已完成')).toBeInTheDocument()
  expect(screen.queryByText('进行中')).not.toBeInTheDocument()
  expect(screen.getByText('缺陷数据未采集，暂不统计')).toBeInTheDocument()
  expect(screen.queryByText(/0 个缺陷/)).not.toBeInTheDocument()
  const kpiSection = screen.getByLabelText('迭代核心指标')
  expect(within(kpiSection).getByText('缺陷收敛率').closest('div')?.parentElement).toHaveTextContent('—')
  fireEvent.click(screen.getByRole('button', { name: /更新数据/ }))
  await waitFor(() => expect(fetchMock.mock.calls.some(([input, init]) =>
    String(input).includes('/daily-metrics/') && init?.method === 'PUT')).toBe(true))
  await waitFor(() => expect(message.success).toHaveBeenCalled())
  expect(await screen.findByText('共 4 个缺陷')).toBeInTheDocument()
  expect(screen.queryByText('缺陷数据未采集，暂不统计')).not.toBeInTheDocument()
  expect(within(kpiSection).getByText('缺陷收敛率').closest('div')?.parentElement).toHaveTextContent('50%')
  expect(message.error).not.toHaveBeenCalled()
  expect(screen.queryByText(/选择本人禅道授权/)).not.toBeInTheDocument()
  client.clear()
})

it('单日快照与零缺陷时展示完整日期轴趋势及迭代测试单需求下钻', async () => {
  const snapshot = {
    snapshotDate: '2026-12-16',
    function: { total: 198, executed: 0, pending: 198, success: 0, failed: 0 },
    api: { total: 0, executed: 0, pending: 0, success: 0, failed: 0 },
    ui: { total: 0, executed: 0, pending: 0, success: 0, failed: 0 },
    bug: { total: 0, resolved: 0, closed: 0, unresolved: 0, fatal: 0, serious: 0, normal: 0, suggestion: 0 },
  }
  const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
    const path = String(input)
    const data = path.endsWith('/sprints/s1')
      ? { sprintId: 's1', projectId: 'p1', name: '1.3.0', status: 'completed', startTime: '2026-12-01', endTime: '2026-12-16' }
      : path.endsWith('/projects/p1')
        ? { projectId: 'p1', name: '项目', permissions: ['read', 'execute'] }
        : path.includes('/daily-metrics/') ? snapshot
          : path.includes('/daily-metrics?') ? { items: [snapshot], total: 1 }
            : path.includes('/test-orders')
              ? { items: [{ orderId: 'order-1', name: '1.3.0 回归测试单', testedVersion: 'v1.3.0', entriesTotal: 96, entriesExecuted: 0, status: 'pending' }], total: 1 }
              : path.includes('/requirements')
                ? { items: [{ requirementId: 'req-1', name: '多币种账单汇总', documentFilename: 'settlement.docx' }], total: 1 }
                : { items: [], total: 0 }
    return new Response(JSON.stringify({ code: 0, message: 'ok', data }))
  })
  const client = renderPage()
  expect(await screen.findByText('当前无缺陷记录')).toBeInTheDocument()
  expect(screen.getByText('周期 2026-12-01 ~ 2026-12-16')).toBeInTheDocument()
  expect(screen.getByText(/已采集 1 \/ 7 天快照/)).toBeInTheDocument()
  expect(await screen.findByRole('link', { name: '1.3.0 回归测试单' })).toHaveAttribute('href', '/test-orders/order-1')
  expect(await screen.findByRole('link', { name: '多币种账单汇总' })).toHaveAttribute('href', '/requirements/req-1')
  const bugTotal = screen.getByRole('button', { name: 'Bug 总数' })
  fireEvent.click(bugTotal)
  expect(bugTotal).toHaveAttribute('aria-pressed', 'false')
  expect(screen.getByRole('button', { name: '总数' })).toHaveAttribute('aria-pressed', 'true')
  fireEvent.click(screen.getByRole('button', { name: '近 14 天' }))
  await waitFor(() => expect(fetchMock.mock.calls.filter(([input]) => String(input).includes('/daily-metrics?')).length).toBeGreaterThanOrEqual(2))
  client.clear()
})

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={client}><MemoryRouter initialEntries={['/projects/p1/sprints/s1']}>
    <Routes><Route path="/projects/:projectId/sprints/:sprintId" element={<SprintDetailPage />} /></Routes>
  </MemoryRouter></QueryClientProvider>)
  return client
}

function mockSprintFetch(reportRuns: unknown[], runDetail?: unknown) {
  return vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
    const path = String(input)
    const data = path.endsWith('/sprints/s1')
      ? { sprintId: 's1', projectId: 'p1', name: '当前迭代', status: 'running' }
      : path.endsWith('/projects/p1')
        ? { projectId: 'p1', name: '项目', permissions: ['read', 'manage', 'execute', 'write'] }
        : path.includes('/daily-metrics/') ? { snapshotDate: '2026-11-20', function: { total: 2, executed: 2, pending: 0, success: 2, failed: 0 }, bug: null }
          : path.includes('/daily-metrics?') ? { items: [{ snapshotDate: '2026-11-20', function: { total: 2, executed: 2, pending: 0, success: 2, failed: 0 }, bug: null }], total: 1 }
            : path.includes('/test-report-generate-runs') && !path.includes('/v1/test-report-generate-runs/')
              ? { items: reportRuns, total: reportRuns.length }
              : path.includes('/v1/test-report-generate-runs/') && runDetail
                ? runDetail
                : { items: [], total: 0 }
    return new Response(JSON.stringify({ code: 0, message: 'ok', data }))
  })
}

it('报告历史打开后展示当前迭代的运行记录', async () => {
  mockSprintFetch([{ runId: 'run-1', status: 'success', createdAt: '2026-11-20T10:00:00Z' }])
  renderPage()
  fireEvent.click(await screen.findByRole('button', { name: '报告历史' }))
  const drawer = await screen.findByRole('dialog')
  expect(within(drawer).getByText('测试报告历史')).toBeInTheDocument()
  expect(await within(drawer).findByText('成功')).toBeInTheDocument()
})

it('查看最近一次成功报告并导出 PDF', async () => {
  vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:report')
  vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
  const fetchMock = mockSprintFetch(
    [{ runId: 'run-1', status: 'success', createdAt: '2026-11-20T10:00:00Z' }],
    { runId: 'run-1', status: 'success', resultYaml: '# 迭代报告\n\n正文内容' },
  )
  renderPage()
  const viewButton = await screen.findByRole('button', { name: /查看报告/ })
  await waitFor(() => expect(viewButton).toBeEnabled())
  fireEvent.click(viewButton)
  expect(await screen.findByText('迭代报告')).toBeInTheDocument()
  expect(screen.getByText('正文内容')).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: /导出 PDF/ }))
  await waitFor(() => expect(fetchMock.mock.calls.some(([input]) => String(input).endsWith('/run-1/pdf'))).toBe(true))
})

