import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, expect, it, vi } from 'vitest'
import RuntimePage from './RuntimePage'
import { runtimeApi } from '../api/runtime.api'

afterEach(() => { cleanup(); vi.restoreAllMocks() })

function mount(adminId?: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={client}><RuntimePage adminId={adminId} /></QueryClientProvider>)
}

it('does not request the inventory without an administrator', () => {
  const load = vi.spyOn(runtimeApi, 'overview')
  mount()
  expect(load).not.toHaveBeenCalled()
  expect(screen.getByText('仅系统管理员可以访问运行中心')).toBeInTheDocument()
})

it('shows queue pressure and drains a node without changing its labels', async () => {
  const user = userEvent.setup()
  vi.spyOn(runtimeApi, 'overview').mockResolvedValue({
    tasks: [], projects: {}, policies: [],
    queues: [{ domain: 'perf', pending: 2, active: 1, unknown: 0, oldestSeconds: 81 }],
    nodes: [{ domain: 'perf', workerId: 'perf-1', active: 1, labels: ['east'], draining: false,
      capabilities: ['perf-spec-1.1'], online: true, lastSeenAt: '2026-12-15T00:00:00Z' }],
  })
  const save = vi.spyOn(runtimeApi, 'node').mockResolvedValue({})
  mount('admin')
  expect(await screen.findByText('81 秒')).toBeInTheDocument()
  await user.click(screen.getByText('执行节点'))
  expect(screen.getByText('perf-1')).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: /设\s*置/ }))
  await user.click(await screen.findByRole('switch'))
  await user.click(screen.getByRole('button', { name: /保\s*存/ }))
  expect(save).toHaveBeenCalledWith({ workerId: 'perf-1', domain: 'perf', draining: true, labels: ['east'] })
})

it('loads database statistics only on the database tab', async () => {
  vi.spyOn(runtimeApi, 'overview').mockResolvedValue({ tasks: [], projects: {}, policies: [], queues: [], nodes: [] })
  const load = vi.spyOn(runtimeApi, 'database').mockResolvedValue({
    total: 100, slow: 1, errors: 0, samples: 100, p95: 10, p99: 45, size: 10, checkedout: 1, overflow: 0,
    locks: {}, tables: [{ name: 'perf_runs', rows: 5000, bytes: 1048576 }],
  })
  mount('admin')
  expect(load).not.toHaveBeenCalled()
  await userEvent.click(screen.getByText('数据库'))
  expect(await screen.findByText('perf_runs')).toBeInTheDocument()
  expect(screen.getByText('10 / 45 ms')).toBeInTheDocument()
})
