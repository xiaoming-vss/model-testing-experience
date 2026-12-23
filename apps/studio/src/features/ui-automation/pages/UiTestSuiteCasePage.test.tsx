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
}

const rows = [1, 2].map(index => ({
  ...item, caseName: '用例' + index, caseId: 'case-' + index, itemId: 'item-' + index, suiteId: 'suite-1', enabled: true, orderNo: index,
}))

function mockDetailApis() {
  vi.spyOn(api, 'getUiTestSuite').mockResolvedValue({ name: '冒烟', projectId: 'project-1', suiteId: 'suite-1', itemCount: 2 })
  vi.spyOn(api, 'listUiSuiteItems').mockResolvedValue(list(rows))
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
  const runButton = screen.getByRole('button', { name: '运行测试集' })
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
  const runButton = screen.getByRole('button', { name: '运行测试集' })
  await waitFor(() => expect(runButton).toBeEnabled())
  await userEvent.setup().click(runButton)

  // 一次列全缺失的变量，而不是逐个报错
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

it('按条目 ID 提交完整顺序，集内停用不会修改用例本体', async () => {
  const reorder = vi.spyOn(api, 'reorderUiSuiteItems').mockResolvedValue({ items: rows })
  const toggle = vi.spyOn(api, 'updateUiSuiteItem').mockResolvedValue(rows[0])
  renderPage()
  expect(await screen.findByRole('link', { name: '用例1' })).toHaveAttribute('href', '/ui-cases/case-1')
  expect(screen.getByRole('navigation', { name: '面包屑' })).toHaveTextContent('UI 测试冒烟')
  fireEvent.click(screen.getByLabelText('下移 用例1'))
  await waitFor(() => expect(reorder).toHaveBeenCalledWith('suite-1', ['item-2', 'item-1']))
  await waitFor(() => expect(screen.getByLabelText('启用 用例1')).toBeEnabled())
  fireEvent.click(screen.getByLabelText('启用 用例1'))
  await waitFor(() => expect(toggle).toHaveBeenCalledWith('suite-1', 'item-1', false))
})

it('选择有效用例时禁用已有引用并批量追加', async () => {
  const candidates = [1, 3, 4].map(index => ({ ...item, caseId: 'case-' + index, name: '候选' + index }))
  vi.spyOn(api, 'listProjectUiCases').mockResolvedValue(list(candidates))
  const add = vi.spyOn(api, 'addUiSuiteItems').mockResolvedValue({ items: [], addedCount: 2, skippedCount: 0 })
  renderPage()
  await screen.findByText('用例1')
  fireEvent.click(screen.getByText('从 UI 用例库勾选引用'))
  expect(await screen.findByLabelText('候选1')).toBeDisabled()
  fireEvent.click(screen.getByLabelText('候选3'))
  fireEvent.click(screen.getByLabelText('候选4'))
  fireEvent.click(screen.getByText('添加引用（2）'))
  await waitFor(() => expect(add).toHaveBeenCalledWith('suite-1', ['case-3', 'case-4']))
})
