import * as debugStreamModule from '@/domain/runs/startDebugStream'
import { UiTestSuiteCasePage } from '@/features/ui-automation/pages/UiTestSuiteCasePage'
import { api, ApiError } from '@/services/api'
import { TestThemeProvider as ThemeProvider } from '@/test/TestThemeProvider'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

vi.mock('@/domain/projects/hooks/useProjectAccess', () => ({
  useProjectAccess: () => ({ can: () => true, loading: false, error: null }),
}))
vi.mock('@/shared/utils/feedback', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/shared/utils/feedback')>()),
  message: { success: vi.fn(), warning: vi.fn(), error: vi.fn(), info: vi.fn() },
}))

const list = <T,>(items: T[]) => Object.assign([...items], { items, total: items.length })
const item = {
  caseId: 'case-1', name: '登录成功-跳转工作台', projectId: 'project-1', module: '账号', requirementId: null,
  softwareRepositoryId: null, softwareRepositoryName: null, requirementName: null, stepCount: 2, invalidatedAt: null,
  functionLinks: [], suiteRefs: [], suiteRefCount: 0, createdAt: '', updatedAt: '',
  stepsJson: [
    { orderNo: 1, stepName: '打开登录页', keyword: 'open', operationValue: 'http://localhost:5173/login', enabled: true },
    { orderNo: 2, stepName: '输入用户名', keyword: 'input', locatorType: 'placeholder', locatorValue: '请输入用户名', operationValue: 'admin', enabled: true },
  ],
}

const rows = [1, 2].map((index) => ({
  ...item, caseName: '用例' + index, caseId: 'case-' + index, itemId: 'item-' + index, suiteId: 'suite-1', enabled: true, orderNo: index,
}))

function mockDetailApis() {
  vi.spyOn(api, 'getUiTestSuite').mockResolvedValue({ name: '冒烟', projectId: 'project-1', suiteId: 'suite-1', itemCount: 2 })
  vi.spyOn(api, 'listUiSuiteItems').mockResolvedValue(list(rows))
  vi.spyOn(api, 'getUiCase').mockResolvedValue(item)
  vi.spyOn(api, 'getUiTestSuiteRuns').mockResolvedValue(list([]))
  vi.spyOn(api, 'getApiEnvironments').mockResolvedValue(
    list([{ environmentId: 'env-ui-1', kind: 'ui', name: 'UI 环境', baseUrl: 'http://127.0.0.1:5173', isDefault: true }]),
  )
  vi.spyOn(api, 'getApiEnvironmentVars').mockResolvedValue(
    list([
      { envVarId: 'var-1', environmentId: 'env-ui-1', varKey: 'token', value: 'abc' },
      { envVarId: 'var-2', environmentId: 'env-ui-1', varKey: 'userId', value: '42' },
    ]),
  )
}

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = render(
    <QueryClientProvider client={client}>
      <ThemeProvider>
        <MemoryRouter initialEntries={['/ui-automation/suites/suite-1']}>
          <Routes>
            <Route path="/ui-automation/suites/:suiteId" element={<UiTestSuiteCasePage />} />
          </Routes>
        </MemoryRouter>
      </ThemeProvider>
    </QueryClientProvider>,
  )
  return { ...view, client }
}

beforeEach(() => {
  mockDetailApis()
})

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.clearAllMocks()
})

it('运行结束后自动补取最终报告，报告明细正常显示', async () => {
  let status = 'running'
  const summary = () => ({ suiteRunId: 'suite-run-2', suiteId: 'suite-1', status, totalCount: 1, successCount: status === 'success' ? 1 : 0 })
  vi.spyOn(api, 'runUiTestSuite').mockImplementation(async () => summary())
  vi.spyOn(api, 'getUiTestSuiteRun').mockImplementation(async () => summary())
  const report = vi.spyOn(api, 'getUiTestSuiteRunReport').mockImplementation(async () => ({
    ...summary(),
    items: status === 'success' ? [{ caseId: 'case-1', caseName: '最终完成用例', status: 'success' }] : [],
  }))
  const { client } = renderPage()
  await screen.findByText('冒烟')
  const runButton = screen.getByRole('button', { name: /运行测试集/ })
  await waitFor(() => expect(runButton).toBeEnabled())
  await userEvent.setup().click(runButton)
  await waitFor(() => expect(report).toHaveBeenCalled())
  status = 'success'
  client.setQueryData(['uiTestSuiteRun', 'suite-run-2'], summary())
  await screen.findByText('最终完成用例')
  expect(report.mock.calls.length).toBeGreaterThanOrEqual(2)
  client.clear()
})

it('运行前缺变量时弹窗内联补齐，保存后自动重新提交运行', async () => {
  const error = new ApiError('运行前缺少变量', 3008, 400, {
    missingVariables: [
      { caseId: 'case-1', caseName: '登录成功-跳转工作台', stepName: '输入用户名', field: 'operationValue', name: 'username', kind: 'environment' },
      { caseId: 'case-1', caseName: '登录成功-跳转工作台', stepName: '输入用户名', field: 'operationValue', name: 'password', kind: 'environment' },
    ],
  })
  const run = vi
    .spyOn(api, 'runUiTestSuite')
    .mockRejectedValueOnce(error)
    .mockResolvedValue({ suiteRunId: 'suite-run-2', status: 'running' })
  const createVar = vi
    .spyOn(api, 'createApiEnvironmentVar')
    .mockResolvedValue({ varKey: 'username', value: 'admin' })
  const { client } = renderPage()

  await screen.findByText('冒烟')
  const runButton = screen.getByRole('button', { name: /运行测试集/ })
  await waitFor(() => expect(runButton).toBeEnabled())
  await userEvent.setup().click(runButton)

  await screen.findByText('运行前缺少变量')
  const modal = within(document.querySelector('.ant-modal') as HTMLElement)
  expect(modal.getByText('username')).toBeInTheDocument()
  expect(modal.getByText('password')).toBeInTheDocument()

  const user = userEvent.setup()
  await user.type(modal.getByPlaceholderText('请输入 username 的值'), 'admin')
  await user.type(modal.getByPlaceholderText('请输入 password 的值'), 'secret')
  await user.click(modal.getByRole('button', { name: '保存并重新运行' }))

  await waitFor(() =>
    expect(createVar).toHaveBeenCalledWith('env-ui-1', { varKey: 'username', value: 'admin' }),
  )
  expect(createVar).toHaveBeenCalledWith('env-ui-1', { varKey: 'password', value: 'secret' })
  await waitFor(() => expect(run).toHaveBeenCalledTimes(2))
  client.clear()
})

it('左侧队列拖拽重排与开关生效，右侧支持原地编辑步骤并保存', async () => {
  const reorder = vi.spyOn(api, 'reorderUiSuiteItems').mockResolvedValue({ items: rows })
  const toggle = vi.spyOn(api, 'updateUiSuiteItem').mockResolvedValue(rows[0])
  const saveCase = vi.spyOn(api, 'updateUiCase').mockResolvedValue(item)
  const { container, client } = renderPage()
  await screen.findByText('冒烟')

  expect(screen.getByRole('navigation', { name: '面包屑' })).toHaveTextContent('UI 测试冒烟')
  expect(await screen.findByRole('tab', { name: /步骤编辑/ })).toBeInTheDocument()
  const tabs = within(screen.getByRole('tablist', { name: '测试集用例工作区' }))
  expect(tabs.getAllByRole('tab')).toHaveLength(2)
  expect(tabs.getByRole('tab', { name: '调试结果' })).toBeInTheDocument()
  expect(tabs.queryByRole('tab', { name: /执行回放|执行日志|运行变量/ })).toBeNull()
  expect(screen.getByRole('button', { name: /独立调试运行/ })).toBeInTheDocument()

  // Drag-reorder item-1 after item-2
  const firstItem = container.querySelector('[data-suite-item-index="0"]') as HTMLElement
  const secondItem = container.querySelector('[data-suite-item-index="1"]') as HTMLElement
  vi.spyOn(secondItem, 'getBoundingClientRect').mockReturnValue({
    top: 100, bottom: 140, left: 0, right: 320, width: 320, height: 40, x: 0, y: 100, toJSON: () => ({}),
  })
  fireEvent.dragStart(firstItem, { dataTransfer: { effectAllowed: '' } })
  fireEvent.dragOver(secondItem, { clientY: 135 })
  fireEvent.drop(secondItem, { clientY: 135 })
  await waitFor(() => expect(reorder).toHaveBeenCalledWith('suite-1', ['item-2', 'item-1']))

  // Toggle enabled in suite
  await waitFor(() => expect(screen.getByLabelText('启用 用例1')).toBeEnabled())
  fireEvent.click(screen.getByLabelText('启用 用例1'))
  await waitFor(() => expect(toggle).toHaveBeenCalledWith('suite-1', 'item-1', false))

  // Edit step inline inside suite and save without leaving page
  const user = userEvent.setup()
  const stepNameInput = await screen.findByPlaceholderText('点击输入步骤名称')
  await user.clear(stepNameInput)
  await user.type(stepNameInput, '原地修改后的登录页')
  await user.click(screen.getByRole('button', { name: /保存步骤/ }))
  await waitFor(() => expect(saveCase).toHaveBeenCalled())
  expect(saveCase.mock.calls[0][1].stepsJson?.[0]?.stepName).toBe('原地修改后的登录页')
  client.clear()
})

it('独立调试运行携带当前测试集 suiteId，调试结果展示运行配置、定位失败步骤并双向同步日志与回放', async () => {
  vi.spyOn(api, 'getUiTestSuite').mockResolvedValue({
    name: '冒烟',
    projectId: 'project-1',
    suiteId: 'suite-1',
    itemCount: 2,
    viewportWidth: 1280,
    viewportHeight: 720,
    screenshotPolicy: 'after_each_step',
  })
  const stepResults = [
    { orderNo: 1, stepName: '打开登录页', keyword: 'open', status: 'success' },
    { orderNo: 2, stepName: '检查标题', keyword: 'assert', status: 'failed' },
  ]
  const result = { runId: 'debug-run-1', status: 'failed', stepResults }
  vi.spyOn(api, 'getUiTestCaseRun').mockResolvedValue(result)
  const startStream = vi.spyOn(debugStreamModule, 'startDebugStream').mockResolvedValue({
    initial: {
      runId: 'debug-run-1',
      caseId: 'case-1',
      suiteId: 'suite-1',
      status: 'running',
      snapshot: {
        suite: { viewportWidth: 1280, viewportHeight: 720, screenshotPolicy: 'after_each_step' },
      },
      stepResults: [],
    },
    activate: vi.fn(),
    abort: vi.fn(),
  })
  const { client } = renderPage()
  await screen.findByText('冒烟')

  const debugButton = await screen.findByRole('button', { name: /独立调试运行/ })
  await waitFor(() => expect(debugButton).toBeEnabled())
  await userEvent.setup().click(debugButton)

  await waitFor(() =>
    expect(startStream).toHaveBeenCalledWith(
      'ui-case',
      'case-1',
      { environmentId: 'env-ui-1', suiteId: 'suite-1' },
      expect.any(Function),
    ),
  )
  expect(await screen.findByRole('tab', { name: /调试结果.*1\/2/, selected: true })).toBeInTheDocument()
  expect(screen.getByText('1280×720')).toBeInTheDocument()
  expect(screen.getByText('每个步骤后截图')).toBeInTheDocument()
  expect(await screen.findByText('Step 2: assert（检查标题）')).toBeVisible()
  const logs = within(screen.getByRole('log', { name: '执行日志' }))
  fireEvent.click(logs.getByRole('button', { name: /打开登录页/ }))
  expect(screen.getByText('Step 1: open（打开登录页）')).toBeVisible()

  client.setQueryData(['uiTestCaseRun', result.runId], {
    ...result, stepResults: [stepResults[0], { ...stepResults[1], durationMs: 123 }],
  })
  await screen.findByText(/123/, { selector: '[role="log"] button' })
  expect(screen.getByText('Step 1: open（打开登录页）')).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: '下一步' }))
  expect(logs.getByRole('button', { name: /检查标题/ })).toHaveAttribute('aria-current', 'step')
  client.clear()
})
