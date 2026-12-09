import { seedOwnerProject } from '@/test/projectAccess'
import { useWorkbenchStore } from '@/domain/projects/store/workbench.store'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { api } from '@/services/api'
import { message } from '@/shared/utils/feedback'
import { formatTime } from '@/utils/format'
import { ApiAutomationPage } from './ApiAutomationPage'

vi.mock('@/shared/utils/feedback', () => ({ message: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/domain/projects/hooks/useProjectRequirementOptions', () => ({
  useProjectRequirementOptions: () => ({
    allRequirements: [
      { requirementId: 'req-1', name: '安装部署', sprintId: 'sprint-1', sprintName: 'V1.0.0 迭代' },
      { requirementId: 'req-2', name: '目标需求', sprintId: 'sprint-1', sprintName: 'V1.0.0 迭代' },
    ],
    allRequirementsQuery: { isLoading: false, error: null },
    requirementNameMap: new Map([['req-1', '安装部署'], ['req-2', '目标需求']]),
    requirementSprintMap: new Map([['req-1', 'sprint-1'], ['req-2', 'sprint-1']]),
    sprintNameMap: new Map([['sprint-1', 'V1.0.0 迭代']]),
  }),
}))

const collection = {
  collectionId: 'collection-1',
  requirementId: 'req-1',
  name: 'dev-a',
  description: '转换链路接口集',
  createdAt: '2026-08-05T11:03:24',
  updatedAt: '2026-08-05T11:03:24',
}

const environment = {
  environmentId: 'environment-1',
  projectId: 'project-1',
  name: 'dev',
  baseUrl: 'http://127.0.0.1:9000',
  isDefault: true,
  updatedAt: '2026-07-29T14:54:52',
}

const envVars = [
  { envVarId: 'var-1', environmentId: 'environment-1', varKey: 'TOKEN', value: 'x' },
  { envVarId: 'var-2', environmentId: 'environment-1', varKey: 'HOST', value: 'y' },
]

function listResponse<T>(items: T[]) {
  return Object.assign([...items], { items, total: items.length })
}

function renderPage(client: QueryClient) {
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <ApiAutomationPage />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

function buildClient() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  seedOwnerProject(client)
  return client
}

/** 图标按钮没有文字，只能按 aria-label 取。 */
function iconButton(label: string, scope: ParentNode = document) {
  const node = scope.querySelector(`[aria-label="${label}"]`)
  if (!node) throw new Error(`找不到图标按钮：${label}`)
  return node as HTMLButtonElement
}

beforeEach(() => {
  useWorkbenchStore.setState({ activeProjectId: 'project-1' })
})

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.clearAllMocks()
})

it('列出测试集，并在头部卡片里展示当前环境信息', async () => {
  vi.spyOn(api, 'getProjectApiCollections').mockImplementation(async () => listResponse([collection]))
  const environments = vi
    .spyOn(api, 'getApiEnvironments')
    .mockImplementation(async () => listResponse([environment]))
  const vars = vi
    .spyOn(api, 'getApiEnvironmentVars')
    .mockImplementation(async () => listResponse(envVars))
  const client = buildClient()
  renderPage(client)

  await screen.findByText('dev-a')
  expect(screen.getByText('安装部署')).toBeInTheDocument()
  expect(screen.getByText('需求关联')).toBeInTheDocument()
  expect(screen.getByText('转换链路接口集')).toBeInTheDocument()
  // 卡片 footer 保留最近更新；描述与归属不再占用表格列。
  expect(screen.getByText(`最近更新 ${formatTime(collection.updatedAt)}`)).toBeInTheDocument()
  expect(document.querySelectorAll('.entity-card')).toHaveLength(1)
  expect(screen.getByRole('link', { name: 'dev-a' })).toHaveAttribute(
    'href',
    '/api-automation/collections/collection-1',
  )

  expect(environments.mock.calls[0][0]).toBe('project-1')
  expect(vars).not.toHaveBeenCalled()
  client.clear()
})

it('搜索按名称与描述在本地过滤，清空后恢复', async () => {
  const other = { ...collection, collectionId: 'collection-2', name: 'smoke-b', description: '' }
  vi.spyOn(api, 'getProjectApiCollections').mockImplementation(async () =>
    listResponse([collection, other]),
  )
  vi.spyOn(api, 'getApiEnvironments').mockImplementation(async () => listResponse([environment]))
  vi.spyOn(api, 'getApiEnvironmentVars').mockImplementation(async () => listResponse(envVars))
  const client = buildClient()
  renderPage(client)

  await screen.findByText('dev-a')
  const user = userEvent.setup()
  const search = screen.getByPlaceholderText('搜索测试集名称 / 描述')

  // 描述命中
  await user.type(search, '转换链路')
  await waitFor(() => expect(screen.queryByText('smoke-b')).toBeNull())
  expect(screen.getByText('dev-a')).toBeInTheDocument()

  await user.clear(search)
  await waitFor(() => expect(screen.getByText('smoke-b')).toBeInTheDocument())
  client.clear()
})

it('搜索无结果时空态给出清空入口，而不是新建入口', async () => {
  vi.spyOn(api, 'getProjectApiCollections').mockImplementation(async () => listResponse([collection]))
  vi.spyOn(api, 'getApiEnvironments').mockImplementation(async () => listResponse([environment]))
  vi.spyOn(api, 'getApiEnvironmentVars').mockImplementation(async () => listResponse(envVars))
  const client = buildClient()
  renderPage(client)

  await screen.findByText('dev-a')
  await userEvent.setup().type(screen.getByPlaceholderText('搜索测试集名称 / 描述'), '不存在的东西')

  expect(await screen.findByText('没有符合搜索条件的API测试集')).toBeInTheDocument()
  // 空态里给的是清空搜索，不是新建入口（工具栏上的新建按钮仍在，这里只看表格卡片内）
  const card = within(document.querySelector('.api-test-card-body') as HTMLElement)
  expect(card.queryByText('新建API测试集')).toBeNull()

  await userEvent.setup().click(screen.getByText('清空搜索'))
  await waitFor(() => expect(screen.getByText('dev-a')).toBeInTheDocument())
  client.clear()
})

it('有环境时行内运行按钮提交当前环境，没有环境时不可用', async () => {
  vi.spyOn(api, 'getProjectApiCollections').mockImplementation(async () => listResponse([collection]))
  const run = vi
    .spyOn(api, 'runApiCollection')
    .mockImplementation(async () => ({ status: 'success' }))
  const environments = vi
    .spyOn(api, 'getApiEnvironments')
    .mockImplementation(async () => listResponse([environment]))
  vi.spyOn(api, 'getApiEnvironmentVars').mockImplementation(async () => listResponse(envVars))
  const client = buildClient()
  const { container } = renderPage(client)

  await screen.findByText('dev-a')
  await waitFor(() => expect(iconButton('运行API测试集', container)).toBeEnabled())
  await userEvent.setup().click(iconButton('运行API测试集', container))

  await waitFor(() =>
    expect(run).toHaveBeenCalledWith('collection-1', {
      environmentId: 'environment-1',
    }),
  )
  client.clear()

  // 没有环境可选时，运行按钮禁用（而不是点了才提示）
  cleanup()
  environments.mockImplementation(async () => listResponse([]))
  const clientWithoutEnv = buildClient()
  const second = renderPage(clientWithoutEnv)
  await screen.findByText('dev-a')
  expect(iconButton('运行API测试集', second.container)).toBeDisabled()
  clientWithoutEnv.clear()
})

it('把排队或执行中的运行回执提示为已开始运行，而不是仅已触发', async () => {
  vi.spyOn(api, 'getProjectApiCollections').mockImplementation(async () => listResponse([collection]))
  const run = vi
    .spyOn(api, 'runApiCollection')
    .mockResolvedValueOnce({ status: 'queued' })
    .mockResolvedValueOnce({ status: 'running' })
  vi.spyOn(api, 'getApiEnvironments').mockImplementation(async () => listResponse([environment]))
  vi.spyOn(api, 'getApiEnvironmentVars').mockImplementation(async () => listResponse(envVars))
  const client = buildClient()
  const { container } = renderPage(client)

  await screen.findByText('dev-a')
  await waitFor(() => expect(iconButton('运行API测试集', container)).toBeEnabled())

  // 后端 mark_claimed 会把运行写成 queued：此时已经开跑，提示不能退回「已触发」。
  await userEvent.setup().click(iconButton('运行API测试集', container))
  await waitFor(() =>
    expect(message.success).toHaveBeenCalledWith('已开始运行，可在API测试集详情查看运行记录'),
  )

  await waitFor(() => expect(iconButton('运行API测试集', container)).toBeEnabled())
  await userEvent.setup().click(iconButton('运行API测试集', container))
  await waitFor(() => expect(run).toHaveBeenCalledTimes(2))
  await waitFor(() => expect(message.success).toHaveBeenCalledTimes(2))
  expect(message.success).toHaveBeenLastCalledWith('已开始运行，可在API测试集详情查看运行记录')
  client.clear()
})

it('编辑所属需求后提交归属并刷新导入目标', async () => {
  vi.spyOn(api, 'getProjectApiCollections').mockImplementation(async () => listResponse([collection]))
  vi.spyOn(api, 'getApiEnvironments').mockImplementation(async () => listResponse([environment]))
  vi.spyOn(api, 'getRequirements').mockImplementation(async () => listResponse([
    { requirementId: 'req-1', name: '安装部署', sprintId: 'sprint-1' },
    { requirementId: 'req-2', name: '目标需求', sprintId: 'sprint-1' },
  ]))
  const update = vi.spyOn(api, 'updateApiCollection').mockResolvedValue({ ...collection, requirementId: 'req-2' })
  const client = buildClient()
  const invalidate = vi.spyOn(client, 'invalidateQueries')
  const { container } = renderPage(client)
  const user = userEvent.setup()
  await screen.findByText('dev-a')
  await user.click(iconButton('编辑API测试集', container))
  const drawer = (await screen.findByText('编辑API测试集', { selector: '.ant-drawer-title' })).closest('.ant-drawer') as HTMLElement
  const requirement = within(drawer).getByLabelText('所属需求')
  await user.click(requirement)
  await user.click(await screen.findByText('目标需求'))
  await user.click(within(drawer).getByRole('button', { name: '保存' }))
  await waitFor(() => expect(update).toHaveBeenCalledWith('collection-1', { requirementId: 'req-2' }))
  expect(invalidate).toHaveBeenCalledWith({ queryKey: ['generationChain', 'req-1', 'api', 'importOptions'] })
  expect(invalidate).toHaveBeenCalledWith({ queryKey: ['generationChain', 'req-2', 'api', 'importOptions'] })
  client.clear()
})

it('未关联需求的项目级测试集在卡片上显示项目级归属', async () => {
  vi.spyOn(api, 'getProjectApiCollections').mockImplementation(async () =>
    listResponse([{ ...collection, requirementId: null }]),
  )
  vi.spyOn(api, 'getApiEnvironments').mockImplementation(async () => listResponse([environment]))
  vi.spyOn(api, 'getApiEnvironmentVars').mockImplementation(async () => listResponse(envVars))
  const client = buildClient()
  renderPage(client)

  await screen.findByText('dev-a')
  expect(screen.getByText('所属需求')).toBeInTheDocument()
  // 需求列和范围列都显示项目级，表示没有需求关联。
  expect(screen.getAllByText('项目级')).toHaveLength(2)
  client.clear()
})
