import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, expect, it, vi } from 'vitest'
import { api } from '@/services/api'
import { PerfReportPage } from './PerfReportPage'

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

it('筛选接口后查询时间区间，累计值保持全程口径，数据缺失有提示', async () => {
  const from = Date.parse('2026-12-14T08:00:00Z')
  const to = from + 120000
  const runId = 'manual-1'
  vi.spyOn(api, 'getPerfRun').mockResolvedValue({
    runId,
    caseName: '库存',
    caseId: 'case',
    projectId: 'project',
    caseVersion: 1,
    environmentName: 'test',
    environmentId: 'env',
    monitoringConnectionId: 'm',
    monitoringConnectionName: 'Prom',
    status: 'completed',
    triggerType: 'manual',
    triggerUserId: 'u',
    flags: [],
    errorMessage: '',
    dataFiles: [],
    logTail: 'k6-tail-sample-line',
    k6Version: 'v0.54.0',
    templateVersion: 'perf-k6-v2',
    scriptSha256: 'abc123',
    durationMs: 120000,
    summary: { metrics: { http_reqs: { values: { count: 254 } } } },
  })
  vi.spyOn(api, 'getPerfReport').mockResolvedValue({
    runId,
    startedAt: new Date(from).toISOString(),
    finishedAt: new Date(to).toISOString(),
    load: 'vus',
    live: {},
    asOf: null,
    archiveStatus: 'unavailable',
    archiveError: '',
    confirmed: false,
    criteria: [],
    steps: [{ name: '确认库存', method: 'GET', pathTemplate: '/stock', scenario: 'main', stepId: 's1', values: {} }],
  })
  const metrics = vi.spyOn(api, 'getPerfMetrics').mockResolvedValue({
    runId,
    from,
    to,
    resolutionSec: 1,
    source: 'none',
    quality: 'unavailable',
    series: [],
    totals: {},
    warnings: ['no_samples'],
  })
  const client = new QueryClient()
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={['/performance/runs/manual-1/report']}>
        <Routes>
          <Route path="/performance/runs/:runId/report" element={<PerfReportPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )

  expect(await screen.findByText('所选时间内未收到监控样点')).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: '确认库存' }))
  await waitFor(() => expect(metrics.mock.lastCall?.[1].get('stepId')).toBe('s1'))
  const start = screen.getByLabelText('开始时间') as HTMLInputElement
  fireEvent.change(start, {
    target: { value: start.value.slice(0, 14) + String(Number(start.value.slice(14, 16)) + 1).padStart(2, '0') + ':00' },
  })
  fireEvent.submit(start.form!)
  await waitFor(() => expect(metrics.mock.lastCall?.[1].get('from')).toBe(new Date(from + 60000).toISOString()))
  expect(metrics.mock.lastCall?.[1].get('stepId')).toBe('s1')
  expect(screen.getByText('254')).toBeInTheDocument()

  // 切换耗时统计与底部原始档案页签
  fireEvent.click(screen.getByTitle('P99'))
  expect(screen.getByText('响应时间 · P99')).toBeInTheDocument()

  fireEvent.click(screen.getByRole('tab', { name: 'k6 日志' }))
  expect(screen.getByText('k6-tail-sample-line')).toBeInTheDocument()

  fireEvent.click(screen.getByRole('tab', { name: '并排查看' }))
  expect(screen.getByText('运行信息与监控快照')).toBeInTheDocument()
  expect(screen.getByText('k6-tail-sample-line')).toBeInTheDocument()

  client.clear()
})
