import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { api } from '@/services/api'
import type { PerfRun } from '../types'
import { PerfCaseRunConsole } from './PerfCaseRunConsole'

afterEach(() => { cleanup(); vi.useRealTimers(); vi.restoreAllMocks() })

it('运行中更新控制台指标，结束后只显示最终摘要', async () => {
  vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] })
  const run: PerfRun = {
    runId: 'r1', caseId: 'c1', caseVersion: 1, caseName: '健康检查', status: 'queued',
    triggerUserId: 'u1', triggerType: 'manual', projectId: 'p1', environmentId: 'env',
    environmentName: 'test', monitoringConnectionId: 'm1', monitoringConnectionName: 'Prometheus',
    flags: [], errorMessage: '', k6Version: '', templateVersion: '', scriptSha256: '',
    durationMs: 0, logTail: '', dataFiles: [],
  }
  const report = {
    runId: 'r1', startedAt: '2026-12-14T14:00:00Z', finishedAt: null,
    archiveStatus: 'pending', archiveError: '', load: 'vus', criteria: [], steps: [],
    confirmed: false, asOf: '2026-12-14T14:00:20Z',
    live: { requests: 117, iterations: 103, failed: 9, qps: 5.8, p95: 17.7, p99: 44.2 },
  }
  const query = vi.spyOn(api, 'getPerfReport').mockResolvedValue(report)
  const client = new QueryClient()
  const view = (r: PerfRun) => <QueryClientProvider client={client}>
    <PerfCaseRunConsole run={r} loading={false} error={null} refreshing={false} stopping={false}
      canStop={false} totalHistoryCount={1} isViewingHistory={false} tab="overview"
      onTabChange={vi.fn()} onBackToLatest={vi.fn()} onOpenHistory={vi.fn()}
      onRefresh={vi.fn()} onStop={vi.fn()} onCollapse={vi.fn()} />
  </QueryClientProvider>
  const { rerender } = render(view(run))
  expect(query).not.toHaveBeenCalled()
  rerender(view({ ...run, status: 'running', startedAt: report.startedAt }))
  expect(await screen.findByText('117')).toBeInTheDocument()
  expect(screen.getByText('103')).toBeInTheDocument()
  for (const text of ['20 秒', '17.7 ms', '7.69%']) expect(screen.getAllByText(text)).toHaveLength(2)
  expect(screen.getByText('44.2 ms')).toBeInTheDocument()
  expect(screen.getByText('5.8 req/s')).toBeInTheDocument()
  query.mockResolvedValue({ ...report, live: { ...report.live, requests: 140 } })
  act(() => { vi.advanceTimersByTime(3000) })
  await waitFor(() => expect(screen.getByText('140')).toBeInTheDocument())
  query.mockResolvedValue({ ...report, live: {}, liveError: 'query_timeout' })
  fireEvent.click(screen.getByRole('button', { name: /刷新/ }))
  expect(await screen.findByText(/实时指标暂不可用/)).toBeInTheDocument()
  expect(screen.queryByText('140')).not.toBeInTheDocument()
  rerender(view({ ...run, status: 'completed', durationMs: 60000,
    summary: { metrics: { http_reqs: { values: { count: 250 } } } } }))
  expect(screen.getByText('250')).toBeInTheDocument()
  expect(screen.queryByText('140')).not.toBeInTheDocument()
  expect(screen.queryByText('44.2 ms')).not.toBeInTheDocument()
  act(() => { vi.advanceTimersByTime(6000) })
  expect(query).toHaveBeenCalledTimes(3)
  client.clear()
})
