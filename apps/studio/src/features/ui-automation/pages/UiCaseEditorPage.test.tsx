import { UiCaseEditorPage } from '@/features/ui-automation/pages/UiCaseEditorPage'
import * as debugStream from '@/domain/runs/startDebugStream'
import { api } from '@/services/api'
import { TestThemeProvider as ThemeProvider } from '@/test/TestThemeProvider'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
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

const stepsJson = [
  { orderNo: 1, stepName: '打开登录页', keyword: 'open', operationValue: 'http://localhost:5173/login', enabled: true },
  { orderNo: 2, stepName: '输入用户名', keyword: 'input', locatorType: 'placeholder', locatorValue: '请输入用户名', operationValue: 'admin', enabled: true },
]
const caseRun = {
  runId: 'case-run-1',
  status: 'success' as const,
  success: true,
  durationMs: 1840,
  snapshot: { suite: { viewportWidth: 1440 } },
  usedVariables: [
    { name: 'username', value: 'admin', orderNo: 2, secret: false },
    { name: 'password', value: '********', orderNo: 2, secret: true },
  ],
  variableWrites: [
    { name: 'taskId', previousValue: '20', value: '31', orderNo: 1, created: false },
  ],
  stepResults: [
    { orderNo: 1, stepName: '打开登录页', keyword: 'open', status: 'success' as const, success: true, durationMs: 312, startedAt: '2026-09-23T02:42:01.120', screenshotPath: 'http://127.0.0.1:9000/files/step-1.png' },
    { orderNo: 2, stepName: '输入用户名', keyword: 'input', status: 'failed' as const, success: false, durationMs: 45, startedAt: '2026-09-23T02:42:01.442', actualValue: 'admin', errorMessage: '元素未找到', screenshotPath: 'http://127.0.0.1:9000/files/step-2.png' },
  ],
}


vi.mock('../hooks/useUiCaseOptions', () => ({ useUiCaseOptions: () => ({ repositories: [], requirements: [] }) }))
const cases = [{ ...item, stepsJson }]
function mockDetailApis() {
  vi.spyOn(api, 'getUiCase').mockResolvedValue(cases[0])
  vi.spyOn(api, 'getUiTestCaseRun').mockResolvedValue(caseRun)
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
        <MemoryRouter initialEntries={['/ui-cases/case-1']}>
          <Routes>
            <Route path="/ui-cases/:caseId" element={<UiCaseEditorPage />} />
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


async function openCase(name: string) {
  await waitFor(() => expect(screen.getByLabelText('用例名称')).toHaveValue(name))
  await waitFor(() => expect(document.querySelector('[data-step-index="0"]')).toBeVisible())
  return userEvent.setup()
}
it('流程末尾的添加步骤卡片追加步骤并在侧栏编辑', async () => {
  const { container, client } = renderPage()
  await openCase('登录成功-跳转工作台')

  fireEvent.click(screen.getByText('添加步骤'))
  await waitFor(() => expect(screen.getByText('#3 / 3')).toBeInTheDocument())
  const third = container.querySelector('[data-step-index="2"]') as HTMLElement
  expect(third).toBeVisible()
  expect(third).toHaveClass('is-detail')
  expect(within(third).getByPlaceholderText('点击输入步骤名称')).toHaveValue('')
  client.clear()
})

it('从插入动态值弹窗把环境变量插入当前输入框', async () => {
  const { container, client } = renderPage()

  const user = await openCase('登录成功-跳转工作台')
  await user.click(screen.getByRole('button', { name: '下一个步骤' }))
  const cards = container.querySelectorAll('.ui-test-case-step-card')
  const stepCard = cards[1] as HTMLElement
  expect(stepCard).toBeVisible()

  // 定位值在前、操作值在后；这里插入到「输入用户名」的输入值。
  const insertButtons = within(stepCard).getAllByRole('button', { name: /插入变量/ })
  expect(insertButtons).toHaveLength(2)
  await user.click(insertButtons[1])

  const modal = within(await waitFor(() => {
    const node = document.querySelector('.api-env-var-picker-modal')
    expect(node).toBeTruthy()
    return node as HTMLElement
  }))
  expect(modal.getByText('插入动态值')).toBeInTheDocument()
  // 环境变量来自当前选中的 UI 环境，列表默认选中第一个
  expect((await modal.findAllByText('baseUrl')).length).toBeGreaterThan(0)
  expect(modal.getByText('userId')).toBeInTheDocument()
  await user.click(modal.getByRole('button', { name: /token/ }))
  expect(modal.getByText('{{token}}')).toBeInTheDocument()

  await user.click(modal.getByRole('button', { name: '插入变量' }))
  await waitFor(() => expect(within(stepCard).getByDisplayValue(/\{\{token\}\}/)).toBeInTheDocument())
  client.clear()
})

it('快速完成的 UI 调试直接展示实时推送的步骤结果', async () => {
  vi.spyOn(debugStream, 'startDebugStream').mockImplementation(async (_kind, _case, _body, onEvent) => ({
    initial: { runId: 'case-run-live', status: 'pending' },
    abort: vi.fn(),
    activate: () => onEvent({ type: 'finished', data: { ...caseRun, runId: 'case-run-live' } }),
  }))
  const { container, client } = renderPage()
  vi.spyOn(api, 'getUiTestCaseRun').mockRejectedValue(new Error('record already removed'))
  const user = await openCase('登录成功-跳转工作台')
  const pageToolbar = within(container.querySelector('.ui-wb-toolbar') as HTMLElement)
  await user.click(pageToolbar.getByRole('button', { name: /调试运行/ }))
  await waitFor(() => expect(container.querySelector('.ui-wb-replay-overlay')).toHaveTextContent('打开登录页'))
  client.clear()
})

it('最终调试结果不会被较早发出的查询覆盖', async () => {
  let emit!: (event: { type: string; data: unknown }) => void
  let resolveQuery!: (value: { runId: string; status: 'running' }) => void
  const pendingQuery = new Promise<{ runId: string; status: 'running' }>((resolve) => { resolveQuery = resolve })
  vi.spyOn(debugStream, 'startDebugStream').mockImplementation(async (_kind, _case, _body, onEvent) => {
    emit = onEvent
    return { initial: { runId: 'case-run-live', status: 'pending' }, abort: vi.fn(), activate: vi.fn() }
  })
  const getRun = vi.spyOn(api, 'getUiTestCaseRun').mockReturnValue(pendingQuery)
  const { container, client } = renderPage()
  const user = await openCase('登录成功-跳转工作台')
  const pageToolbar = within(container.querySelector('.ui-wb-toolbar') as HTMLElement)
  await user.click(pageToolbar.getByRole('button', { name: /调试运行/ }))
  await waitFor(() => expect(getRun).toHaveBeenCalledWith('case-run-live', expect.any(AbortSignal)))

  act(() => { emit({ type: 'finished', data: { ...caseRun, runId: 'case-run-live' } }) })
  await waitFor(() => expect(client.getQueryData<{ status: string }>(['uiTestCaseRun', 'case-run-live'])?.status).toBe('success'))
  await act(async () => { resolveQuery({ runId: 'case-run-live', status: 'running' }); await pendingQuery })
  expect(client.getQueryData<{ status: string }>(['uiTestCaseRun', 'case-run-live'])?.status).toBe('success')
  client.clear()
})

it('截图接收期间先显示执行结果，旧查询不会覆盖该状态', async () => {
  let emit!: (event: { type: string; data: unknown }) => void
  let resolveQuery!: (value: { runId: string; status: 'running' }) => void
  const pendingQuery = new Promise<{ runId: string; status: 'running' }>((resolve) => { resolveQuery = resolve })
  vi.spyOn(debugStream, 'startDebugStream').mockImplementation(async (_kind, _case, _body, onEvent) => {
    emit = onEvent
    return { initial: { runId: 'case-run-live', status: 'pending' }, abort: vi.fn(), activate: vi.fn() }
  })
  vi.spyOn(api, 'getUiTestCaseRun').mockReturnValue(pendingQuery)
  const { container, client } = renderPage()
  const user = await openCase('登录成功-跳转工作台')
  await user.click(within(container.querySelector('.ui-wb-toolbar') as HTMLElement).getByRole('button', { name: /调试运行/ }))
  act(() => { emit({ type: 'execution_finished', data: { status: 'success' } }) })
  await userEvent.click(screen.getByRole('tab', { name: '执行日志' }))
  await waitFor(() => expect(screen.getByText('执行已结束，正在接收截图等临时产物')).toBeInTheDocument())
  await act(async () => { resolveQuery({ runId: 'case-run-live', status: 'running' }); await pendingQuery })
  expect(client.getQueryData<{ status: string }>(['uiTestCaseRun', 'case-run-live'])?.status).toBe('success')
  act(() => { emit({ type: 'finished', data: { ...caseRun, runId: 'case-run-live' } }) })
  await waitFor(() => expect(screen.queryByText('执行已结束，正在接收截图等临时产物')).not.toBeInTheDocument())
  client.clear()
})

it('底部切换步骤时保留其他步骤的修改并一起保存', async () => {
  const save = vi.spyOn(api, 'updateUiCase').mockResolvedValue(cases[0])
  const { container, client } = renderPage()
  const user = await openCase('登录成功-跳转工作台')
  const first = container.querySelector('[data-step-index="0"]') as HTMLElement
  const second = container.querySelector('[data-step-index="1"]') as HTMLElement
  expect(first).toBeVisible()
  expect(container.querySelector('.ui-step-details-body .ui-test-case-step-add-row')).not.toBeInTheDocument()
  expect(first).toHaveClass('is-detail')
  expect(within(first).queryByRole('button', { name: '折叠步骤' })).not.toBeInTheDocument()
  expect(first.querySelector('.ui-test-case-step-body')).toBeVisible()
  expect(second).not.toBeVisible()
  await user.click(screen.getByRole('switch', { name: '失败后继续' }))
  await user.click(within(first).getByRole('tab', { name: '后置提取' }))
  expect(within(first).getByText('当前没有提取规则')).toBeVisible()
  await user.click(within(first).getByRole('tab', { name: '基础配置' }))
  const firstName = within(first).getByPlaceholderText('点击输入步骤名称')
  await user.clear(firstName)
  await user.type(firstName, '新的打开页面步骤')
  expect(screen.queryByRole('button', { name: '折叠步骤配置' })).not.toBeInTheDocument()
  expect(firstName).toHaveValue('新的打开页面步骤')
  await user.click(screen.getByRole('button', { name: '下一个步骤' }))
  expect(first).not.toBeVisible()
  expect(second).toBeVisible()
  expect(screen.getByRole('switch', { name: '失败后继续' })).not.toBeChecked()
  const secondName = within(second).getByPlaceholderText('点击输入步骤名称')
  await user.clear(secondName)
  await user.type(secondName, '新的用户名步骤')
  const pageToolbar = within(container.querySelector('.ui-wb-toolbar') as HTMLElement)
  await user.click(pageToolbar.getByRole('button', { name: /保存/ }))
  await waitFor(() => expect(save).toHaveBeenCalled())
  const payload = save.mock.calls[0][1]
  const savedSteps = payload.stepsJson!
  expect(savedSteps.map(step => step.stepName)).toEqual(['新的打开页面步骤', '新的用户名步骤'])
  expect(savedSteps[0].continueOnFailure).toBe(true)
  expect(savedSteps[1].continueOnFailure).toBe(false)
  client.clear()
})

it('保存时检查未选中步骤，并切换到有错误的步骤', async () => {
  const save = vi.spyOn(api, 'updateUiCase').mockResolvedValue(cases[0])
  const { container, client } = renderPage()
  const user = await openCase('登录成功-跳转工作台')
  await user.click(screen.getByRole('button', { name: '下一个步骤' }))
  const second = container.querySelector('[data-step-index="1"]') as HTMLElement
  await user.clear(within(second).getByPlaceholderText('点击输入步骤名称'))
  await user.click(screen.getByRole('button', { name: '上一个步骤' }))
  expect(second).not.toBeVisible()
  await user.click(within(container.querySelector('.ui-wb-toolbar') as HTMLElement).getByRole('button', { name: /保存/ }))
  await waitFor(() => expect(second).toBeVisible())
  expect(within(second).getByText('请输入步骤名称')).toBeInTheDocument()
  expect(save).not.toHaveBeenCalled()
  client.clear()
})

it('覆盖与引用抽屉展示引用测试集并支持维护覆盖绑定与复核', async () => {
  const link = {
    linkId: 'link-1', uiCaseId: 'case-1', functionCaseId: 'fc-1', functionCaseTitle: '密码登录', functionCaseModule: '认证',
    requirementId: null, requirementName: null, functionCaseInvalidated: false, coverage: 'partial' as const,
    source: 'manual' as const, limitations: '缺少短信校验', needsReview: true, reviewReason: '上游内容已变更',
    reviewedAt: null, createdAt: '', updatedAt: '',
  }
  vi.spyOn(api, 'getUiCase').mockResolvedValue({
    ...cases[0],
    functionLinks: [link],
    suiteRefs: [{ itemId: 'item-1', suiteId: 'suite-1', suiteName: '冒烟测试集', enabled: true, orderNo: 1 }],
    suiteRefCount: 1,
  })
  const review = vi.spyOn(api, 'reviewUiCaseFunctionLink').mockResolvedValue(link)
  const update = vi.spyOn(api, 'updateUiCaseFunctionLink').mockResolvedValue(link)
  const { client } = renderPage()
  const user = await openCase('登录成功-跳转工作台')
  await user.click(screen.getByRole('button', { name: /覆盖与引用/ }))
  const drawer = within(await screen.findByRole('dialog'))
  expect(drawer.getByText(/冒烟测试集/)).toHaveAttribute('href', '/ui-automation/suites/suite-1')
  await user.click(drawer.getByText('确认已复核'))
  await waitFor(() => expect(review).toHaveBeenCalledWith('case-1', 'link-1'))
  fireEvent.change(drawer.getByLabelText('覆盖限制'), { target: { value: '仅主链路' } })
  await user.click(drawer.getByText('保存限制'))
  await waitFor(() => expect(update).toHaveBeenCalledWith('case-1', 'link-1', { limitations: '仅主链路' }))
  client.clear()
})
