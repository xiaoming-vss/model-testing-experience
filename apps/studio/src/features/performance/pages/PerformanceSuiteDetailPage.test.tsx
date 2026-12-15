import { deferred } from '@/test/deferred'
import { useWorkbenchStore } from '@/domain/projects/store/workbench.store'
import { seedOwnerProject } from '@/test/projectAccess'
import { listResponse } from '@/test/listResponse'
import { notifyManager, QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { api } from '@/services/api'
import { message } from '@/shared/utils/feedback'
import type { PerfCase, PerfRun, PerfSuite } from '../types'
import * as files from '@/shared/api/files'
import { beginPerfCaseWrite, clearPerfCaseDrafts } from '../utils/perfDraftStore'
import { buildDefaultPerfYaml } from '../utils/perf'
import { PerformanceSuiteDetailPage } from './PerformanceSuiteDetailPage'

vi.mock('@/shared/utils/feedback', () => ({
  message: { success: vi.fn(), error: vi.fn(), warning: vi.fn() },
}))

const suite: PerfSuite = {
  suiteId: 'suite-1',
  projectId: 'project-1',
  name: '订单压测',
  description: '核心链路',
  caseCount: 1,
  stepCount: 1,
  dataFileCount: 0,
  loadModels: ['vus'],
  lastRunStatus: '',
  lastRunOutcome: '',
  createdBy: 'user-1',
  createdAt: '2026-09-27T09:00:00Z',
  updatedAt: '2026-09-27T10:00:00Z',
  cases: [{
    caseId: 'case-1',
    projectId: 'project-1',
    suiteId: 'suite-1',
    orderNo: 1,
    name: '登录下单',
    version: 1,
    dataFiles: [],
    yaml: buildDefaultPerfYaml('登录下单'),
    createdAt: '2026-09-27T09:00:00Z',
    updatedAt: '2026-09-27T10:00:00Z',
  }],
}

const environment = {
  environmentId: 'env-1',
  projectId: 'project-1',
  kind: 'perf' as const,
  name: '性能环境',
  baseUrl: 'http://perf.local',
  isDefault: true,
}

function mockRunOptions() {
  vi.spyOn(api, 'listMonitoringConnections').mockResolvedValue(listResponse([{
    connectionId: 'monitoring-1',
    projectId: 'project-1',
    name: 'Prometheus',
    remoteWriteUrl: 'http://prom.local/api/v1/write',
    remoteWriteAuthType: 'none',
    hasRemoteWriteCredentials: false,
    enabled: true,
  }]))
  vi.spyOn(api, 'getSprints').mockResolvedValue(listResponse([]))
}

function renderPage(client: QueryClient, path = '/performance/suites/suite-1') {
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/performance/suites/:suiteId" element={<PerformanceSuiteDetailPage />} />
          <Route path="/testing" element={<div>性能测试占位</div>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  useWorkbenchStore.setState({ activeProjectId: 'project-1' })
})

afterEach(() => {
  cleanup()
  clearPerfCaseDrafts()
  vi.restoreAllMocks()
  vi.clearAllMocks()
})

it('渲染性能测试集和当前用例表单', async () => {
  const getSuite = vi.spyOn(api, 'getPerfSuite').mockResolvedValue(suite)
  vi.spyOn(api, 'getApiEnvironments').mockResolvedValue(listResponse([environment]))
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  seedOwnerProject(client)
  renderPage(client)

  expect(await screen.findByRole('heading', { name: '订单压测' })).toBeInTheDocument()
  expect(screen.getByText('1 个用例')).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: /编辑信息/ })).not.toBeInTheDocument()
  expect(screen.getByText(/1 个 VU，持续 10s/)).toBeInTheDocument()
  expect(screen.getByLabelText('用例名称')).toHaveValue('登录下单')
  expect(getSuite).toHaveBeenCalledWith('suite-1')
  client.clear()
})

it('切换运行契约 YAML 视图', async () => {
  vi.spyOn(api, 'getPerfSuite').mockResolvedValue(suite)
  vi.spyOn(api, 'getApiEnvironments').mockResolvedValue(listResponse([environment]))
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  seedOwnerProject(client)
  renderPage(client)

  await screen.findByLabelText('用例名称')
  await userEvent.click(screen.getByRole('radio', { name: 'YAML' }).closest('label')!)

  expect(await screen.findByText('运行契约')).toBeInTheDocument()
  expect(screen.getByText(/只读，用于排查与 Worker 契约对照/)).toBeInTheDocument()
  client.clear()
})

it('打开新增性能用例弹窗', async () => {
  vi.spyOn(api, 'getPerfSuite').mockResolvedValue(suite)
  vi.spyOn(api, 'getApiEnvironments').mockResolvedValue(listResponse([environment]))
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  seedOwnerProject(client)
  renderPage(client)

  await screen.findByLabelText('用例名称')
  await userEvent.click(screen.getByRole('button', { name: '新增用例' }))

  expect(await screen.findByText('新增性能用例')).toBeInTheDocument()
  expect(screen.getByPlaceholderText('例如：登录后查询订单')).toBeInTheDocument()
  client.clear()
})

it('删除性能用例需要二次确认并从测试集中移除', async () => {
  vi.spyOn(api, 'getPerfSuite')
    .mockResolvedValueOnce(suite)
    .mockResolvedValue({ ...suite, cases: [], caseCount: 0 })
  vi.spyOn(api, 'getApiEnvironments').mockResolvedValue(listResponse([environment]))
  const deleteCase = vi.spyOn(api, 'deletePerfCase').mockResolvedValue({})
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  seedOwnerProject(client)
  renderPage(client)

  await screen.findByLabelText('用例名称')
  await userEvent.click(screen.getByRole('button', { name: '删除用例 登录下单' }))
  expect(await screen.findByText('确认删除该用例？')).toBeInTheDocument()
  expect(deleteCase).not.toHaveBeenCalled()

  await userEvent.click(screen.getByRole('button', { name: /^删\s*除$/ }))
  await waitFor(() => expect(deleteCase).toHaveBeenCalledWith('case-1'))
  await waitFor(() => expect(screen.queryByText('登录下单')).not.toBeInTheDocument())
  client.clear()
})

it('只有当前用例显示删除入口', async () => {
  const secondCase = { ...suite.cases[0], caseId: 'case-2', name: '查询订单', orderNo: 2 }
  vi.spyOn(api, 'getPerfSuite').mockResolvedValue({ ...suite, cases: [...suite.cases, secondCase], caseCount: 2 })
  vi.spyOn(api, 'getApiEnvironments').mockResolvedValue(listResponse([environment]))
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  seedOwnerProject(client)
  renderPage(client)

  expect(await screen.findByRole('button', { name: '删除用例 登录下单' })).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: '删除用例 查询订单' })).not.toBeInTheDocument()

  await userEvent.click(screen.getByRole('button', { name: /^2\s*查询订单/ }))
  expect(await screen.findByRole('button', { name: '删除用例 查询订单' })).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: '删除用例 登录下单' })).not.toBeInTheDocument()
  client.clear()
})

it('失效用例在树中标记，状态胶囊只显示失效，运行弹窗排除失效用例', async () => {
  const secondCase = { ...suite.cases[0], caseId: 'case-2', name: '查询订单', orderNo: 2 }
  vi.spyOn(api, 'getPerfSuite').mockResolvedValue({
    ...suite,
    cases: [{ ...suite.cases[0], invalidatedAt: '2026-11-22T02:30:00Z' }, secondCase],
    caseCount: 2,
  })
  vi.spyOn(api, 'getApiEnvironments').mockResolvedValue(listResponse([environment]))
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  seedOwnerProject(client)
  renderPage(client)

  expect(await screen.findByText('2 个用例 · 1 已失效')).toBeInTheDocument()
  expect(screen.getByText(/已失效/, { selector: '.tp-tone-tag' })).toBeInTheDocument()

  const statusChips = () =>
    [...document.querySelectorAll<HTMLButtonElement>('.tp-chip')]
  await userEvent.click(statusChips().find((chip) => chip.textContent === '已失效')!)
  await waitFor(() => expect(screen.queryByText('查询订单')).toBeNull())
  expect(screen.getByText('登录下单')).toBeInTheDocument()

  await userEvent.click(statusChips().find((chip) => chip.textContent === '全部')!)
  await userEvent.click(screen.getByRole('button', { name: '运行测试集' }))

  expect(await screen.findByText(/已排除 1 条失效用例/)).toBeInTheDocument()
  const modal = document.querySelector('.ant-modal') as HTMLElement
  expect(modal).toHaveTextContent('1 条有效用例')
  expect(within(modal).getByText('查询订单')).toBeInTheDocument()
  expect(within(modal).queryByText('登录下单')).toBeNull()
  client.clear()
})

it('从「用例状态」弹窗批量标记失效', async () => {
  vi.spyOn(api, 'getPerfSuite').mockResolvedValue(suite)
  vi.spyOn(api, 'getApiEnvironments').mockResolvedValue(listResponse([environment]))
  const batch = vi
    .spyOn(api, 'batchInvalidatePerfCases')
    .mockResolvedValue({ caseIds: ['case-1'], updatedCount: 1 })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  seedOwnerProject(client)
  renderPage(client)

  await screen.findByLabelText('用例名称')
  await userEvent.click(screen.getByRole('button', { name: '用例状态' }))

  const checkboxes = [...document.querySelectorAll<HTMLInputElement>('.ant-modal input[type="checkbox"]')]
  await userEvent.click(checkboxes[1])
  await userEvent.click(screen.getByRole('button', { name: '标记失效' }))

  await waitFor(() =>
    expect(batch).toHaveBeenCalledWith('project-1', ['case-1'], true),
  )
  client.clear()
})

it('选中用例提供运行与运行记录入口，失效时禁用运行', async () => {
  vi.spyOn(api, 'getPerfSuite').mockResolvedValue({
    ...suite,
    cases: [{ ...suite.cases[0], invalidatedAt: '2026-11-22T02:30:00Z' }],
  })
  vi.spyOn(api, 'getApiEnvironments').mockResolvedValue(listResponse([environment]))
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  seedOwnerProject(client)
  renderPage(client)

  expect(await screen.findByRole('button', { name: '运行用例 登录下单' })).toBeDisabled()
  expect(screen.getByRole('button', { name: '查看用例 登录下单 的运行记录' })).toBeInTheDocument()
  expect(screen.getByRole('button', { name: '删除用例 登录下单' })).toBeInTheDocument()
  client.clear()
})

it('单用例运行记录弹窗按当前用例加载，点击回填到底部控制台', async () => {
  const caseRunSummary = {
    runId: 'case-run-1',
    caseId: 'case-1',
    projectId: 'project-1',
    caseVersion: 1,
    caseName: '登录下单',
    environmentId: 'env-1',
    environmentName: '性能环境',
    monitoringConnectionId: 'monitoring-1',
    monitoringConnectionName: 'Prometheus',
    triggerUserId: 'user-1',
    triggerType: 'manual',
    status: 'completed' as const,
    outcome: '' as const,
    flags: [],
    errorMessage: '',
    k6Version: 'v0.54.0',
    templateVersion: '1.0',
    scriptSha256: 'abc123',
    durationMs: 12000,
    startedAt: '2026-09-27T10:00:00Z',
    finishedAt: '2026-09-27T10:00:12Z',
  }
  const caseRunDetail: PerfRun = {
    ...caseRunSummary,
    summary: {
      metrics: {
        http_reqs: { values: { count: 1200, rate: 100 } },
        iterations: { values: { count: 600 } },
        http_req_duration: { values: { 'p(95)': 42.5, 'p(99)': 88.0 } },
        http_req_failed: { values: { rate: 0.01 } },
      },
    },
    logTail: 'k6 done',
    dataFiles: [],
    monitoring: { connectionId: 'monitoring-1', name: 'Prometheus', remoteWriteUrl: 'http://prom.local/api/v1/write' },
  }
  vi.spyOn(api, 'getPerfSuite').mockResolvedValue(suite)
  vi.spyOn(api, 'getApiEnvironments').mockResolvedValue(listResponse([environment]))
  const listRuns = vi.spyOn(api, 'listPerfRuns').mockResolvedValue(listResponse([caseRunSummary], 1))
  vi.spyOn(api, 'getPerfRun').mockResolvedValue(caseRunDetail)
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  seedOwnerProject(client)
  renderPage(client)

  await screen.findByLabelText('用例名称')
  await userEvent.click(screen.getByRole('button', { name: '查看用例 登录下单 的运行记录' }))

  const dialog = await screen.findByRole('dialog')
  expect(within(dialog).getByText(/单用例运行记录/)).toBeInTheDocument()
  expect(await within(dialog).findByText('case-run-1')).toBeInTheDocument()
  expect(listRuns).toHaveBeenCalledWith('project-1', expect.objectContaining({
    caseId: 'case-1',
    triggerType: 'manual',
  }))

  expect(within(dialog).getByRole('link', { name: /查看报告/ })).toHaveAttribute('target', '_blank')
  await userEvent.click(within(dialog).getByText('case-run-1'))
  expect(await screen.findByText('单用例运行结果')).toBeInTheDocument()
  expect(await screen.findByText('1,200')).toBeInTheDocument()
  await waitFor(() => expect(screen.getByRole('link', { name: '查看报告（新标签页）' })).toHaveAttribute('href', '/performance/runs/case-run-1/report'))
  client.clear()
})

it('单用例运行提交环境与监控接入并在底部控制台展示结果', async () => {
  const startedRun: PerfRun = {
    runId: 'case-run-1',
    caseId: 'case-1',
    projectId: 'project-1',
    caseVersion: 1,
    caseName: '登录下单',
    environmentId: 'env-1',
    environmentName: '性能环境',
    monitoringConnectionId: 'monitoring-1',
    monitoringConnectionName: 'Prometheus',
    triggerUserId: 'user-1',
    triggerType: 'manual',
    status: 'queued',
    outcome: '',
    flags: [],
    errorMessage: '',
    k6Version: '',
    templateVersion: '',
    scriptSha256: '',
    durationMs: 0,
    logTail: '',
    dataFiles: [],
  }
  vi.spyOn(api, 'getPerfSuite').mockResolvedValue(suite)
  vi.spyOn(api, 'getApiEnvironments').mockResolvedValue(listResponse([environment]))
  vi.spyOn(api, 'listPerfRuns').mockResolvedValue(listResponse([], 0))
  vi.spyOn(api, 'getPerfRun').mockResolvedValue(startedRun)
  mockRunOptions()
  const startRun = vi.spyOn(api, 'startPerfRun').mockResolvedValue(startedRun)
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  seedOwnerProject(client)
  renderPage(client)

  await screen.findByLabelText('用例名称')
  await userEvent.click(screen.getByRole('button', { name: '运行用例 登录下单' }))

  const dialog = await screen.findByRole('dialog')
  expect(within(dialog).getByText('运行用例')).toBeInTheDocument()
  const submit = within(dialog).getByRole('button', { name: '开始运行' })
  await waitFor(() => expect(submit).toBeEnabled())
  await userEvent.click(submit)

  await waitFor(() => expect(startRun).toHaveBeenCalledWith('case-1', {
    environmentId: 'env-1',
    monitoringConnectionId: 'monitoring-1',
  }))
  expect(await screen.findByText('单用例运行结果')).toBeInTheDocument()
  expect(screen.getByText('case-run-1')).toBeInTheDocument()
  client.clear()
})

it('测试集运行记录弹窗进入测试集报告弹窗并展开用例明细', async () => {
  const suiteRunSummary = {
    suiteRunId: 'suite-run-1',
    suiteId: 'suite-1',
    projectId: 'project-1',
    sprintName: '2026-S12',
    suiteName: '订单压测',
    environmentId: 'env-1',
    environmentName: '性能环境',
    monitoringConnectionId: 'monitoring-1',
    monitoringConnectionName: 'Prometheus',
    triggerUserId: 'user-1',
    triggerType: 'manual',
    status: 'completed' as const,
    outcome: '' as const,
    totalCount: 1,
    completedCount: 1,
    failedCount: 0,
    skippedCount: 0,
    errorMessage: '',
    durationMs: 18000,
    startedAt: '2026-09-27T10:00:00Z',
    finishedAt: '2026-09-27T10:00:18Z',
  }
  vi.spyOn(api, 'getPerfSuite').mockResolvedValue(suite)
  vi.spyOn(api, 'getApiEnvironments').mockResolvedValue(listResponse([environment]))
  vi.spyOn(api, 'listPerfSuiteRuns').mockResolvedValue(listResponse([suiteRunSummary], 1))
  vi.spyOn(api, 'getPerfSuiteRun').mockResolvedValue({
    ...suiteRunSummary,
    items: [{
      itemId: 'item-1',
      caseId: 'case-1',
      caseName: '登录下单',
      orderNo: 1,
      status: 'completed',
      outcome: '',
      childRunId: 'child-run-1',
      errorMessage: '',
      startedAt: '2026-09-27T10:00:00Z',
      finishedAt: '2026-09-27T10:00:18Z',
      durationMs: 18000,
      load: { model: 'vus', vus: 10, duration: '18s' },
      summary: {
        metrics: {
          http_reqs: { values: { count: 900, rate: 50 } },
          iterations: { values: { count: 450 } },
          http_req_duration: { values: { 'p(95)': 35.2, 'p(99)': 61.8 } },
          http_req_failed: { values: { rate: 0 } },
        },
      },
      logTail: 'suite item k6 log',
      flags: [],
      k6Version: 'v0.54.0',
    }],
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  seedOwnerProject(client)
  renderPage(client)

  await screen.findByLabelText('用例名称')
  await userEvent.click(await screen.findByRole('button', { name: /运行记录 \(1\)/ }))

  const historyDialog = await screen.findByRole('dialog')
  expect(await within(historyDialog).findByText('suite-run-1')).toBeInTheDocument()
  await userEvent.click(within(historyDialog).getByText('suite-run-1'))

  const reportHeading = await screen.findByText(/性能测试集报告/)
  const reportDialog = reportHeading.closest('[role="dialog"]') as HTMLElement
  expect(within(reportDialog).getByText('10 VUs · 18s')).toBeInTheDocument()
  await userEvent.click(within(reportDialog).getByRole('button', { name: /#1.*登录下单/ }))
  expect(await within(reportDialog).findByText('childRunId：child-run-1')).toBeInTheDocument()
  expect(within(reportDialog).getByText('35.2 ms')).toBeInTheDocument()
  client.clear()
})

it('有未保存修改时不发起单用例运行', async () => {
  vi.spyOn(api, 'getPerfSuite').mockResolvedValue(suite)
  vi.spyOn(api, 'getApiEnvironments').mockResolvedValue(listResponse([environment]))
  mockRunOptions()
  const startRun = vi.spyOn(api, 'startPerfRun')
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  seedOwnerProject(client)
  renderPage(client)

  const nameInput = await screen.findByLabelText('用例名称')
  await userEvent.clear(nameInput)
  await userEvent.type(nameInput, '登录下单改')
  await userEvent.click(screen.getByRole('button', { name: '运行用例 登录下单' }))

  expect(message.warning).toHaveBeenCalledWith('当前用例有未保存修改，请先保存后再运行')
  expect(startRun).not.toHaveBeenCalled()
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  client.clear()
})

function mountTwoCases() {
  const second = {
    ...suite.cases[0], caseId: 'case-2', orderNo: 2, name: '查询订单',
    yaml: buildDefaultPerfYaml('查询订单'),
  }
  vi.spyOn(api, 'getPerfSuite').mockResolvedValue({ ...suite, caseCount: 2, cases: [...suite.cases, second] })
  vi.spyOn(api, 'getApiEnvironments').mockResolvedValue(listResponse([environment]))
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  seedOwnerProject(client)
  const view = renderPage(client)
  return { second, client, view }
}

it.each(['上传关联', '编辑保存'])('B 的保存先于 A 的%s完成，A 的回执只更新 A 的缓存', async operation => {
  const { second, client } = mountTwoCases()
  const user = userEvent.setup()
  const attachment = { fileId: 'file-a', filename: 'a.csv', size: 3, sha256: 'abc' }
  let finishA!: (value: PerfCase) => void
  const save = vi.spyOn(api, 'updatePerfCase')
    .mockReturnValueOnce(new Promise(resolve => { finishA = resolve }))
    .mockImplementationOnce(async (_id, payload) => ({
      ...second, name: payload.name!, yaml: payload.yaml!, version: 2, createdBy: 'user-1',
    }))
  vi.spyOn(files, 'uploadStoredFile').mockResolvedValue(attachment.fileId)
  const name = await screen.findByLabelText('用例名称')
  const isAttachment = operation === '上传关联'
  if (isAttachment) {
    const uploadInput = document.querySelector<HTMLInputElement>('input[type=file]')!
    await user.upload(uploadInput, new File(['a,b'], attachment.filename))
  } else {
    fireEvent.change(name, { target: { value: '新的登录下单' } })
    await user.click(screen.getByRole('button', { name: '保存用例' }))
  }
  await waitFor(() => expect(save).toHaveBeenCalledOnce())
  const [submittedId, submitted] = save.mock.calls[0]
  expect(submittedId).toBe('case-1')
  if (isAttachment) expect(submitted.dataFileIds).toEqual([attachment.fileId])

  await user.click(screen.getByRole('button', { name: /查询订单.*个接口/ }))
  fireEvent.change(screen.getByLabelText('用例名称'), { target: { value: '新的查询订单' } })
  await user.click(screen.getByRole('button', { name: '保存用例' }))
  await waitFor(() => expect(message.success).toHaveBeenCalledWith('性能用例已保存'))
  const savedB = client.getQueryData<PerfSuite>(['perfSuite', 'suite-1'])!.cases[1]
  expect(savedB.name).toBe('新的查询订单')
  const savedA: PerfCase = {
    ...suite.cases[0], name: submitted.name ?? suite.cases[0].name, yaml: submitted.yaml!,
    version: 2, createdBy: 'user-1', dataFiles: isAttachment ? [attachment] : [],
  }
  await act(async () => finishA(savedA))
  expect(client.getQueryData<PerfSuite>(['perfSuite', 'suite-1'])!.cases).toEqual([
    expect.objectContaining({ caseId: 'case-1', version: 2, yaml: savedA.yaml, dataFiles: savedA.dataFiles }), savedB,
  ])
  expect(screen.queryByText('a.csv')).not.toBeInTheDocument()
  expect(screen.queryByText('有未保存修改')).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: /登录下单.*个接口/ }))
  expect(screen.getByLabelText('用例名称')).toHaveValue(savedA.name)
  if (isAttachment) expect(await screen.findByText('a.csv')).toBeInTheDocument()
  client.clear()
})

it.each(['当前用例', '另一用例', '改回原名并切走'])('保存期间在%s编辑，重开后仍能提交后续草稿', async location => {
  const { client } = mountTwoCases()
  const user = userEvent.setup()
  let finishSave!: (value: PerfCase) => void
  const save = vi.spyOn(api, 'updatePerfCase')
    .mockReturnValueOnce(new Promise(resolve => { finishSave = resolve }))
    .mockImplementationOnce(async (_id, payload) => ({
      ...suite.cases[0], name: payload.name!, yaml: payload.yaml!, version: 3, createdBy: 'user-1',
    }))
  fireEvent.change(await screen.findByLabelText('用例名称'), { target: { value: '提交的登录用例' } })
  await user.click(screen.getByRole('button', { name: '保存用例' }))
  await waitFor(() => expect(save).toHaveBeenCalledOnce())
  const submitted = save.mock.calls[0][1]
  await user.click(screen.getByRole('button', { name: /查询订单.*个接口/ }))
  await user.click(screen.getByRole('button', { name: /登录下单.*个接口/ }))
  const draftName = location === '改回原名并切走' ? suite.cases[0].name : '提交后的新草稿'
  fireEvent.change(screen.getByLabelText('用例名称'), { target: { value: draftName } })
  if (location !== '当前用例') await user.click(screen.getByRole('button', { name: /查询订单.*个接口/ }))
  await act(async () => finishSave({
    ...suite.cases[0], name: submitted.name!, yaml: submitted.yaml!,
    version: 2, createdBy: 'user-1',
  }))
  if (location === '当前用例') await user.click(screen.getByRole('button', { name: /查询订单.*个接口/ }))
  await user.click(await screen.findByRole('button', { name: /提交的登录用例.*个接口/ }))
  expect(screen.getByLabelText('用例名称')).toHaveValue(draftName)
  expect(screen.getByText('有未保存修改')).toBeInTheDocument()
  expect(client.getQueryData<PerfSuite>(['perfSuite', 'suite-1'])?.cases[0].name).toBe('提交的登录用例')
  expect(screen.queryByText('草稿和已保存用例存在冲突')).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: '保存用例' }))
  await waitFor(() => expect(save).toHaveBeenCalledTimes(2))
  expect(save.mock.calls[1]).toEqual(['case-1', {
    name: draftName, yaml: expect.stringContaining(draftName),
  }])
  client.clear()
})

it.each(['基线先完成', '列表先完成'])('新建用例与旧用例基线并发读取时，%s仍保留新用例', async order => {
  const baselineRead = deferred<PerfSuite>()
  const createListRead = deferred<PerfSuite>()
  const first = suite.cases[0]
  const refreshed = {
    ...first, name: '甲已更新的用例', version: 2, yaml: buildDefaultPerfYaml('甲已更新的用例'),
  }
  const created: PerfCase = {
    ...first, caseId: 'new-case', orderNo: 2, name: '新用例',
    yaml: buildDefaultPerfYaml('新用例'), createdBy: 'user-b',
  }
  const baseline = { ...suite, cases: [refreshed] }
  const listWithCreated = { ...suite, caseCount: 2, cases: [refreshed, created] }
  const read = vi.spyOn(api, 'getPerfSuite')
    .mockResolvedValueOnce(suite)
    .mockImplementation((_suiteId, options) => options?.cache === 'no-store' ? baselineRead.promise : createListRead.promise)
  const create = vi.spyOn(api, 'createPerfCase').mockResolvedValue(created)
  vi.spyOn(api, 'getApiEnvironments').mockResolvedValue(listResponse([environment]))
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  seedOwnerProject(client)
  const oldWrite = beginPerfCaseWrite(first.caseId, { type: 'save' })!
  oldWrite.markDispatched()
  clearPerfCaseDrafts()
  renderPage(client)
  const user = userEvent.setup()
  const editorName = () => document.querySelector('input[aria-label="用例名称"]')
  await waitFor(() => expect(editorName()).toHaveValue(first.name))
  act(() => oldWrite.release())
  await waitFor(() => expect(read).toHaveBeenCalledWith(suite.suiteId, expect.objectContaining({ cache: 'no-store' })))

  await user.click(screen.getByRole('button', { name: '添加用例' }))
  const dialog = await screen.findByRole('dialog')
  fireEvent.change(within(dialog).getByRole('textbox'), { target: { value: created.name } })
  await user.click(within(dialog).getByRole('button', { name: '创建并编辑' }))
  await waitFor(() => expect(create).toHaveBeenCalledOnce())
  await waitFor(() => expect(read).toHaveBeenCalledTimes(3))

  if (order === '基线先完成') {
    // 在释放列表响应之前，让 React Query 派发基线响应的通知。
    notifyManager.setScheduler(queueMicrotask)
    try {
      await act(async () => baselineRead.resolve(baseline))
    } finally {
      notifyManager.setScheduler(callback => setTimeout(callback, 0))
    }
    expect(client.isFetching({ queryKey: ['perfSuite', suite.suiteId], exact: true })).toBe(1)
    expect(message.success).not.toHaveBeenCalledWith('性能用例已创建')
    await act(async () => createListRead.resolve(listWithCreated))
  } else {
    await act(async () => createListRead.resolve(listWithCreated))
    await waitFor(() => expect(editorName()).toHaveValue(created.name))
    await act(async () => baselineRead.resolve(baseline))
  }

  await waitFor(() => expect(editorName()).toHaveValue(created.name))
  expect(screen.getByRole('button', { name: /新用例.*个接口/ })).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: /甲已更新的用例.*个接口/ }))
  await waitFor(() => expect(editorName()).toHaveValue(refreshed.name))
  expect(client.getQueryData<PerfSuite>(['perfSuite', suite.suiteId])?.cases.map(item => item.caseId)).toEqual([first.caseId, created.caseId])
  client.clear()
})

it('重新挂载同一性能用例后，旧上传完成前不能提交新 YAML', async () => {
  const { client, view } = mountTwoCases()
  const user = userEvent.setup()
  const attachment = { fileId: 'file-a', filename: 'a.csv', size: 3, sha256: 'abc' }
  const upload = deferred<string>()
  const uploadFile = vi.spyOn(files, 'uploadStoredFile').mockReturnValue(upload.promise)
  let persisted: PerfCase = { ...suite.cases[0], createdBy: 'user-1' }
  const save = vi.spyOn(api, 'updatePerfCase').mockImplementation(async (_id, payload) => {
    persisted = {
      ...persisted, name: payload.name ?? persisted.name, yaml: payload.yaml ?? persisted.yaml,
      dataFiles: payload.dataFileIds ? [attachment] : persisted.dataFiles, version: persisted.version + 1,
    }
    return persisted
  })
  await screen.findByLabelText('用例名称')
  await user.upload(document.querySelector('input[type=file]')!, new File(['a,b'], attachment.filename))
  await waitFor(() => expect(uploadFile).toHaveBeenCalledOnce())
  view.unmount()
  renderPage(client)
  const vus = await screen.findByRole('spinbutton', { name: /^VUs/ })
  fireEvent.change(vus, { target: { value: '3' } })
  const saveButton = screen.getByRole('button', { name: '保存用例' })
  expect(saveButton).toBeDisabled()
  await user.click(saveButton)
  expect(save).not.toHaveBeenCalled()
  await act(async () => upload.resolve(attachment.fileId))
  expect(await screen.findByText(attachment.filename)).toBeInTheDocument()
  await user.click(saveButton)
  await waitFor(() => expect(save).toHaveBeenCalledTimes(2))
  expect(save.mock.calls[0][1].dataFileIds).toEqual([attachment.fileId])
  expect(persisted.yaml).toContain('vus: 3')
  expect(persisted.dataFiles).toEqual([attachment])
  client.clear()
})

it.each(['切走再回来', '继续编辑'])('附件回执到达时，%s的同一用例保留草稿并显示附件', async interaction => {
  const { client } = mountTwoCases()
  const user = userEvent.setup()
  const attachment = { fileId: 'file-a', filename: 'a.csv', size: 3, sha256: 'abc' }
  const receipt = deferred<PerfCase>()
  const save = vi.spyOn(api, 'updatePerfCase').mockReturnValue(receipt.promise)
  vi.spyOn(files, 'uploadStoredFile').mockResolvedValue(attachment.fileId)
  await screen.findByLabelText('用例名称')
  await user.upload(document.querySelector('input[type=file]')!, new File(['a,b'], attachment.filename))
  await waitFor(() => expect(save).toHaveBeenCalledOnce())
  if (interaction === '切走再回来') {
    await user.click(screen.getByRole('button', { name: /查询订单.*个接口/ }))
    await user.click(screen.getByRole('button', { name: /登录下单.*个接口/ }))
  } else {
    fireEvent.change(screen.getByLabelText('用例名称'), { target: { value: '这次编辑的名称' } })
  }
  await act(async () => receipt.resolve({
    ...suite.cases[0], version: 2, createdBy: 'user-1', dataFiles: [attachment],
  }))
  expect(await screen.findByText(attachment.filename)).toBeInTheDocument()
  if (interaction === '继续编辑') {
    expect(screen.getByLabelText('用例名称')).toHaveValue('这次编辑的名称')
    expect(screen.getByText('有未保存修改')).toBeInTheDocument()
  } else {
    expect(screen.getByLabelText('用例名称')).toHaveValue(suite.cases[0].name)
    expect(screen.queryByText('有未保存修改')).not.toBeInTheDocument()
  }
  client.clear()
})
