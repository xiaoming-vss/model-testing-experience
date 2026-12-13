import { QueryClient, QueryClientProvider, onlineManager } from '@tanstack/react-query'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useWorkbenchStore } from '@/domain/projects/store/workbench.store'
import { seedOwnerProject } from '@/test/projectAccess'
import { ApiError } from '@/services/api'
import { message } from '@/shared/utils/feedback'
import { interfaceLibraryApi } from '../api/interfaceLibrary.api'
import type { SoftwareRepository, ApiInterface, ApiInterfaceListItem } from '../types'
import { useInterfaceDetailPage, type InterfaceDetailPageModel } from '../hooks/useInterfaceDetailPage'
import { InterfaceDetailTopbar } from '../components/InterfaceDetailTopbar'
import { InterfaceEditorCard } from '../components/InterfaceEditorCard'
import { InterfaceDetailPage } from './InterfaceDetailPage'

vi.mock('@/shared/utils/feedback', () => ({ message: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }))
vi.mock('../api/interfaceLibrary.api', () => ({
  interfaceLibraryApi: {
    getApiInterface: vi.fn(),
    getSoftwareRepositories: vi.fn(),
    getSoftwareRepositoryApiInterfaces: vi.fn(),
    createApiInterface: vi.fn(),
    updateApiInterface: vi.fn(),
    deleteApiInterface: vi.fn(),
    createApiInterfaceGroup: vi.fn(),
    renameApiInterfaceGroup: vi.fn(),
    deleteApiInterfaceGroup: vi.fn(),
    moveApiInterfaceToGroup: vi.fn(),
  },
}))
vi.mock('@/domain/projects/hooks/useProjectRequirementOptions', () => ({
  useProjectRequirementOptions: () => ({
    allRequirements: [
      { requirementId: 'req-1', name: '下单流程', sprintId: 'sprint-1', sprintName: 'V1.0.0' },
    ],
  }),
}))

const app: SoftwareRepository = {
  softwareRepositoryId: 'app-1',
  projectId: 'project-1',
  name: '订单服务',
  description: '',
  basePath: '/api/orders',
  repository: {
    projectId: '41',
    path: 'commerce/order-service',
    name: 'order-service',
    instanceUrl: 'https://gitlab.example.com',
  },
  interfaceGroups: [],
  interfaceCount: 1,
  version: 1,
}

const apiInterface: ApiInterface = {
  interfaceId: 'api-1',
  softwareRepositoryId: 'app-1',
  softwareRepositoryName: '订单服务',
  name: '查询订单',
  method: 'GET',
  path: '/orders/{orderId}',
  description: '按订单号查询',
  tags: ['订单'],
  headers: [
    { enabled: true, name: 'Authorization', type: 'string', required: true, example: 'Bearer token', description: '令牌' },
  ],
  pathParams: [
    { enabled: true, name: 'orderId', type: 'string', required: true, example: 'A001', description: '订单号' },
  ],
  queryParams: [
    { enabled: true, name: 'withItems', type: 'boolean', required: false, example: 'true', description: '是否带明细' },
  ],
  bodyType: 'none',
  bodySchema: null,
  bodyExample: null,
  bodyText: '',
  responseStatus: 200,
  responseDescription: '查询成功',
  responseSchema: { type: 'object' },
  responseExample: { orderId: 'A001' },
  security: null,
  securitySchemes: null,
  version: 2,
  sourceType: 'manual',
  requirements: [{ requirementId: 'req-1', name: '下单流程', sprintId: 'sprint-1', sprintName: 'V1.0.0' }],
  source: { type: 'manual', name: '', url: '', version: '', importedAt: null },
  updatedAt: '2026-11-12T10:00:00',
}

const list = Object.assign([apiInterface as ApiInterfaceListItem], {
  items: [apiInterface as ApiInterfaceListItem],
  total: 1,
})

function dialogOf(element: Element | null): HTMLElement {
  const dialog = element?.closest('[role="dialog"]')
  if (!dialog) throw new Error('dialog not found')
  return dialog as HTMLElement
}

/** The navigation tree opens every repository with its tag groups collapsed. */
async function expandGroup(user: ReturnType<typeof userEvent.setup>, tag: string) {
  await user.click(await screen.findByRole('button', { name: `展开分组「${tag}」` }))
}

function LocationProbe() {
  const location = useLocation()
  return <span data-testid="location-probe">{`${location.pathname}${location.search}`}</span>
}

function LeaveRouteButton() {
  const navigate = useNavigate()
  return (
    <>
      <button type="button" onClick={() => navigate('/outside')}>离开接口详情</button>
      <button type="button" onClick={() => navigate('/asset-library/interfaces/api-1')}>回到接口A</button>
    </>
  )
}

const clients: QueryClient[] = []

function renderPage(path: string, role: 'owner' | 'viewer' = 'owner') {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  clients.push(client)
  if (role === 'owner') {
    seedOwnerProject(client)
  } else {
    useWorkbenchStore.getState().setActiveProjectId('project-1')
    client.setQueryData(['projectAccess', 'project-1'], {
      projectId: 'project-1',
      name: '测试项目',
      role: 'viewer',
      permissions: ['read'],
    })
  }
  return {
    client,
    ...render(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={[path]}>
          <LocationProbe />
          <LeaveRouteButton />
          <Routes>
            <Route path="/asset-library/interfaces/new" element={<InterfaceDetailPage />} />
            <Route path="/asset-library/interfaces/:interfaceId" element={<InterfaceDetailPage />} />
            <Route path="/asset-library" element={<div>接口库列表占位</div>} />
            <Route path="/outside" element={<div>其他页面占位</div>} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    ),
  }
}

describe('InterfaceDetailPage', () => {
  beforeEach(() => {
    vi.mocked(interfaceLibraryApi.getSoftwareRepositories).mockResolvedValue(Object.assign([app], { items: [app], total: 1 }))
    vi.mocked(interfaceLibraryApi.getApiInterface).mockResolvedValue(apiInterface)
    vi.mocked(interfaceLibraryApi.getSoftwareRepositoryApiInterfaces).mockResolvedValue(list)
    vi.mocked(interfaceLibraryApi.updateApiInterface).mockResolvedValue(apiInterface)
    vi.mocked(interfaceLibraryApi.deleteApiInterface).mockResolvedValue(undefined as never)
    vi.mocked(interfaceLibraryApi.createApiInterfaceGroup).mockResolvedValue({
      groupName: '新分组',
      newGroupName: '新分组',
      updatedCount: 0,
    })
    vi.mocked(interfaceLibraryApi.renameApiInterfaceGroup).mockResolvedValue({
      groupName: '订单',
      newGroupName: '订单管理',
      updatedCount: 1,
    })
    vi.mocked(interfaceLibraryApi.deleteApiInterfaceGroup).mockResolvedValue({
      groupName: '订单',
      newGroupName: '',
      updatedCount: 1,
    })
    vi.mocked(interfaceLibraryApi.moveApiInterfaceToGroup).mockResolvedValue({
      ...apiInterface,
      tags: ['订单管理'],
      version: 3,
    })
    vi.mocked(interfaceLibraryApi.createApiInterface).mockResolvedValue({
      ...apiInterface,
      interfaceId: 'api-created',
      name: '创建订单',
      path: '/orders',
    })
  })

  afterEach(() => {
    cleanup()
    clients.splice(0).forEach(client => client.clear())
    onlineManager.setOnline(true)
    vi.clearAllMocks()
  })

  it('keeps a dirty interface draft when canceling a tab switch or close', async () => {
    const other = { ...apiInterface, interfaceId: 'api-tabs-other', name: '另一个接口' }
    vi.mocked(interfaceLibraryApi.getApiInterface).mockImplementation(async id =>
      id === other.interfaceId ? other : apiInterface,
    )
    const user = userEvent.setup()
    renderPage('/asset-library/interfaces/api-tabs-other')
    expect(await screen.findByLabelText('接口名称')).toHaveValue(other.name)
    await user.click(screen.getByRole('button', { name: '回到接口A' }))
    const name = await screen.findByLabelText('接口名称')
    await user.clear(name)
    await user.type(name, '未保存草稿')

    const tabBar = await screen.findByRole('tablist', { name: '已打开的接口标签' })
    await user.click(within(tabBar).getByRole('tab', { name: /另一个接口/ }))
    await user.click(await screen.findByRole('button', { name: '继续编辑' }))
    expect(name).toHaveValue('未保存草稿')

    await user.click(within(tabBar).getByRole('button', { name: '关闭标签 未保存草稿' }))
    await user.click(await screen.findByRole('button', { name: '继续编辑' }))
    expect(name).toHaveValue('未保存草稿')

    await user.click(within(tabBar).getByRole('tab', { name: /另一个接口/ }))
    await user.click(await screen.findByRole('button', { name: '放弃修改' }))
    await waitFor(() => expect(screen.getByLabelText('接口名称')).toHaveValue(other.name))
  })

  it('loads an interface definition and saves edited library fields', async () => {
    const user = userEvent.setup()
    renderPage('/asset-library/interfaces/api-1')

    const nameInput = await screen.findByLabelText('接口名称')
    expect(nameInput).toHaveValue('查询订单')
    expect(screen.getByLabelText('接口路径')).toHaveValue('/orders/{orderId}')
    expect(screen.getByText('/api/orders')).toBeInTheDocument()
    expect(screen.queryByRole('tab', { name: '接口库' })).not.toBeInTheDocument()
    expect(screen.queryByRole('tab', { name: '软件仓库' })).not.toBeInTheDocument()
    expect(screen.getByRole('tab', { name: /参数/ })).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByRole('status')).toHaveTextContent('已保存')
    expect(await screen.findByRole('button', { name: /^订单服务/ })).toBeInTheDocument()
    await expandGroup(user, '订单')
    expect(
      screen.getByRole('button', { name: /GET.*查询订单/ }),
    ).toBeInTheDocument()

    await user.click(screen.getByRole('tab', { name: /请求头/ }))
    expect(screen.getByDisplayValue('Authorization')).toBeInTheDocument()

    await user.clear(nameInput)
    await user.type(nameInput, '订单详情')
    expect(screen.getByRole('status')).toHaveTextContent('有未保存的修改')
    expect(screen.getByRole('button', { name: '保存接口' })).toHaveTextContent('保存更改')
    await user.click(screen.getByRole('button', { name: /保\s*存/ }))

    await waitFor(() => expect(interfaceLibraryApi.updateApiInterface).toHaveBeenCalled())
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('已保存'))
    expect(interfaceLibraryApi.updateApiInterface).toHaveBeenCalledWith(
      'api-1',
      expect.objectContaining({
        name: '订单详情',
        method: 'GET',
        path: '/orders/{orderId}',
        headers: [expect.objectContaining({ name: 'Authorization' })],
        pathParams: [expect.objectContaining({ name: 'orderId', required: true })],
        queryParams: [expect.objectContaining({ name: 'withItems' })],
        responseStatus: 200,
        responseSchema: { type: 'object' },
        responseExample: { orderId: 'A001' },
        requirementIds: ['req-1'],
        tags: ['订单'],
      }),
    )
  })

  it('opens the settings tab with a read-only source rail and no duplicated update time', async () => {
    const user = userEvent.setup()
    renderPage('/asset-library/interfaces/api-1')

    await screen.findByLabelText('接口名称')
    await user.click(screen.getByRole('tab', { name: '设置' }))

    expect(screen.getByText('来源与认证')).toBeInTheDocument()
    expect(screen.getByText('手工创建')).toBeInTheDocument()
    expect(screen.getByText('未声明认证')).toBeInTheDocument()
    expect(screen.getByText('只关联需求；迭代通过需求归属自动推导。')).toBeInTheDocument()
    expect(screen.queryByText('最近更新')).not.toBeInTheDocument()
    expect(screen.queryByText('认证要求')).not.toBeInTheDocument()
  })

  it('loads all software repository interfaces and groups untagged interfaces inside the tree', async () => {
    const user = userEvent.setup()
    const treeItems = Array.from({ length: 11 }, (_, index) => ({
      interfaceId: `api-${index + 1}`,
      softwareRepositoryId: 'app-1',
      softwareRepositoryName: '订单服务',
      name: `接口 ${index + 1}`,
      method: 'GET',
      path: `/orders/${index + 1}`,
      description: '',
      tags: [],
      requirements: [],
      sourceType: 'manual',
      updatedAt: '2026-11-12T10:00:00',
    })) as ApiInterfaceListItem[]
    vi.mocked(interfaceLibraryApi.getSoftwareRepositories).mockResolvedValue(
      Object.assign([{ ...app, interfaceCount: 11 }], {
        items: [{ ...app, interfaceCount: 11 }],
        total: 1,
      }),
    )
    vi.mocked(interfaceLibraryApi.getSoftwareRepositoryApiInterfaces).mockImplementation(
      async (_softwareRepositoryId, options) => {
        const limit = (options?.pageSize ?? 100) > 100 ? treeItems.length : 10
        const items = treeItems.slice(0, limit)
        return Object.assign([...items], { items, total: treeItems.length })
      },
    )
    renderPage('/asset-library/interfaces/api-1')
    expect(await screen.findByText('未分类')).toBeInTheDocument()
    await expandGroup(user, '未分类')

    expect(
      await screen.findByRole('button', { name: /GET.*接口 11/ }),
    ).toBeInTheDocument()
    expect(interfaceLibraryApi.getSoftwareRepositoryApiInterfaces).toHaveBeenCalledWith(
      'app-1',
      expect.objectContaining({ page: 1, pageSize: 200 }),
    )
  })

  it('keeps the tree as the user left it when another interface is opened', async () => {
    const user = userEvent.setup()
    const updatedInterface: ApiInterface = {
      ...apiInterface,
      interfaceId: 'api-2',
      name: '更新订单',
      method: 'PUT',
    }
    const treeItems = [apiInterface as ApiInterfaceListItem, updatedInterface as ApiInterfaceListItem]
    vi.mocked(interfaceLibraryApi.getSoftwareRepositoryApiInterfaces).mockResolvedValue(
      Object.assign([...treeItems], { items: treeItems, total: treeItems.length }),
    )
    vi.mocked(interfaceLibraryApi.getApiInterface).mockImplementation(async interfaceId =>
      interfaceId === 'api-2' ? updatedInterface : apiInterface,
    )
    const { container } = renderPage('/asset-library/interfaces/api-1')
    await expandGroup(user, '订单')
    const scrollArea = container.querySelector('.if-app-tree-scroll') as HTMLElement
    scrollArea.scrollTop = 240
    fireEvent.scroll(scrollArea)

    await user.click(await screen.findByRole('button', { name: /PUT.*更新订单/ }))
    expect(await screen.findByLabelText('接口名称')).toHaveValue('更新订单')

    expect(screen.getByRole('button', { name: '收起分组「订单」' })).toBeInTheDocument()
    expect((container.querySelector('.if-app-tree-scroll') as HTMLElement).scrollTop).toBe(240)
  })

  it('keeps expanded groups when the create page is opened', async () => {
    const user = userEvent.setup()
    renderPage('/asset-library/interfaces/api-1')
    await expandGroup(user, '订单')

    await user.click(await screen.findByRole('button', { name: '新建接口' }))
    expect(await screen.findByLabelText('接口名称')).toHaveValue('')

    expect(screen.getByRole('button', { name: '收起分组「订单」' })).toBeInTheDocument()
  })

  it('shows the OpenAPI import entry when the library has no interfaces', async () => {
    const user = userEvent.setup()
    renderPage('/asset-library/interfaces/new?softwareRepositoryId=app-1')

    const importButton = await screen.findByRole('button', { name: /OpenAPI/ })
    expect(importButton).toBeEnabled()
    await user.click(importButton)

    expect(await screen.findByRole('dialog')).toHaveTextContent('导入 OpenAPI / Swagger')
  })

  it('creates an interface and derives path parameter rows from the path', async () => {
    const user = userEvent.setup()
    renderPage('/asset-library/interfaces/new?softwareRepositoryId=app-1')

    const nameInput = await screen.findByLabelText('接口名称')
    expect(screen.getByRole('status')).toHaveTextContent('新建接口')
    await user.type(nameInput, '创建订单')
    expect(screen.getByRole('status')).toHaveTextContent('有未保存的修改')
    await user.type(screen.getByLabelText('接口路径'), '/orders/{{orderId}')
    await user.click(screen.getByRole('button', { name: '创建接口' }))

    await waitFor(() => expect(interfaceLibraryApi.createApiInterface).toHaveBeenCalled())
    expect(interfaceLibraryApi.createApiInterface).toHaveBeenCalledWith(
      'app-1',
      expect.objectContaining({
        name: '创建订单',
        path: '/orders/{orderId}',
        pathParams: [expect.objectContaining({ name: 'orderId', required: true })],
        bodyType: 'none',
      }),
    )
  })

  it('creates a persisted group from the tree entry', async () => {
    const user = userEvent.setup()
    renderPage('/asset-library/interfaces/api-1')

    await screen.findByRole('button', { name: '分组「订单」更多操作' })
    await user.click(screen.getByRole('button', { name: /新建分组/ }))
    const dialog = dialogOf(
      await screen.findByText(/分组会保存在软件仓库中，即使暂时没有接口也会保留/),
    )
    await user.type(within(dialog).getByLabelText('分组名称'), '新分组')
    await user.click(within(dialog).getByRole('button', { name: /^创\s*建$/ }))

    await waitFor(() =>
      expect(interfaceLibraryApi.createApiInterfaceGroup).toHaveBeenCalledWith('app-1', {
        groupName: '新分组',
      }),
    )
  })

  it('renames a group from the tree and syncs the open interface draft', async () => {
    const user = userEvent.setup()
    renderPage('/asset-library/interfaces/api-1')

    await screen.findByRole('button', { name: '分组「订单」更多操作' })
    await user.click(screen.getByRole('button', { name: '分组「订单」更多操作' }))
    await user.click(await screen.findByText('重命名分组'))
    const dialog = dialogOf(await screen.findByText(/将修改该分组下接口的首个标签/))
    const input = within(dialog).getByLabelText('新分组名称')
    expect(input).toHaveValue('订单')
    await user.clear(input)
    await user.type(input, '订单管理')
    await user.click(within(dialog).getByRole('button', { name: /^保\s*存$/ }))

    await waitFor(() =>
      expect(interfaceLibraryApi.renameApiInterfaceGroup).toHaveBeenCalledWith('app-1', {
        currentGroupName: '订单',
        newGroupName: '订单管理',
      }),
    )
    await user.click(screen.getByRole('tab', { name: '设置' }))
    expect(screen.getByLabelText('接口标签')).toHaveValue('订单管理')
  })

  it('keeps the rename dialog open and reports an existing target group', async () => {
    const user = userEvent.setup()
    vi.mocked(interfaceLibraryApi.renameApiInterfaceGroup).mockRejectedValue(
      new ApiError('目标接口分组已存在', 3819, 409),
    )
    renderPage('/asset-library/interfaces/api-1')

    await screen.findByRole('button', { name: '分组「订单」更多操作' })
    await user.click(screen.getByRole('button', { name: '分组「订单」更多操作' }))
    await user.click(await screen.findByText('重命名分组'))
    const dialog = dialogOf(await screen.findByText(/将修改该分组下接口的首个标签/))
    const input = within(dialog).getByLabelText('新分组名称')
    await user.clear(input)
    await user.type(input, '账户')
    await user.click(within(dialog).getByRole('button', { name: /^保\s*存$/ }))

    await waitFor(() =>
      expect(message.error).toHaveBeenCalledWith('目标接口分组已存在'),
    )
    expect(within(dialog).getByLabelText('新分组名称')).toHaveValue('账户')
  })

  it('removes a group into unclassified and clears the open interface tags', async () => {
    const user = userEvent.setup()
    renderPage('/asset-library/interfaces/api-1')

    await screen.findByRole('button', { name: '分组「订单」更多操作' })
    await user.click(screen.getByRole('button', { name: '分组「订单」更多操作' }))
    await user.click(await screen.findByText('移除分组'))
    const content = await screen.findByText(
      /该组 1 个接口将清除全部标签并归入「未分类」，接口不会被删除，次要标签也会被清除。/,
    )
    expect(content).toBeInTheDocument()
    const dialog = dialogOf(content)
    await user.click(within(dialog).getByRole('button', { name: /^移\s*除\s*分\s*组$/ }))

    await waitFor(() =>
      expect(interfaceLibraryApi.deleteApiInterfaceGroup).toHaveBeenCalledWith('app-1', {
        groupName: '订单',
      }),
    )
    await user.click(screen.getByRole('tab', { name: '设置' }))
    expect(screen.getByLabelText('接口标签')).toHaveValue('')
  })

  it('moves an interface to a new group and applies the returned tags', async () => {
    const user = userEvent.setup()
    renderPage('/asset-library/interfaces/api-1')
    await expandGroup(user, '订单')

    await screen.findByRole('button', { name: /GET.*查询订单/ })
    await user.click(screen.getByRole('button', { name: '查询订单 更多操作' }))
    await user.click(await screen.findByText('移动到分组…'))
    const dialog = dialogOf(await screen.findByText(/移动到已有或新分组会将该标签置顶/))
    await user.type(within(dialog).getByLabelText('目标分组'), '订单管理')
    await user.click(within(dialog).getByRole('button', { name: /^移\s*动$/ }))

    await waitFor(() =>
      expect(interfaceLibraryApi.moveApiInterfaceToGroup).toHaveBeenCalledWith('api-1', {
        groupName: '订单管理',
      }),
    )
    await user.click(screen.getByRole('tab', { name: '设置' }))
    expect(screen.getByLabelText('接口标签')).toHaveValue('订单管理')
  })

  it('does not expose software repository maintenance in the interface library', async () => {
    renderPage('/asset-library/interfaces/api-1')

    await screen.findByRole('button', { name: '分组「订单」更多操作' })
    expect(screen.queryByRole('button', { name: '新建软件仓库' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '编辑订单服务' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '删除订单服务' })).not.toBeInTheDocument()
  })

  it('points to the software repositories page when the project has none', async () => {
    vi.mocked(interfaceLibraryApi.getSoftwareRepositories).mockResolvedValue(
      Object.assign([], { items: [], total: 0 }),
    )
    renderPage('/asset-library/interfaces/new')

    expect(
      await screen.findByText('当前项目还没有软件仓库，请先在「软件仓库」页创建。'),
    ).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '新建软件仓库' })).not.toBeInTheDocument()
  })

  it('renders viewer access as read-only without save or delete actions', async () => {
    const user = userEvent.setup()
    renderPage('/asset-library/interfaces/api-1', 'viewer')

    expect(await screen.findByLabelText('接口名称')).toBeDisabled()
    expect(screen.queryByRole('button', { name: /保\s*存/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /删\s*除/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '新建软件仓库' })).not.toBeInTheDocument()
    await expandGroup(user, '订单')
    expect(
      screen.getByRole('button', { name: /GET.*查询订单/ }),
    ).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: '分组「订单」更多操作' }),
    ).not.toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: '查询订单 更多操作' }),
    ).not.toBeInTheDocument()
  })

  it('updates the submitted interface cache without overwriting a switched interface on late save receipt', async () => {
    const user = userEvent.setup()
    const secondInterface: ApiInterface = {
      ...apiInterface,
      interfaceId: 'api-2',
      name: '更新订单',
      method: 'PUT',
      path: '/orders/{orderId}/update',
      tags: ['订单'],
    }
    const savedFirst: ApiInterface = {
      ...apiInterface,
      name: '查询订单-已保存',
      version: 3,
      updatedAt: '2026-11-12T10:05:00',
    }
    const treeItems = [apiInterface as ApiInterfaceListItem, secondInterface as ApiInterfaceListItem]
    vi.mocked(interfaceLibraryApi.getSoftwareRepositoryApiInterfaces).mockResolvedValue(
      Object.assign([...treeItems], { items: treeItems, total: treeItems.length }),
    )
    let firstServerState = apiInterface
    vi.mocked(interfaceLibraryApi.getApiInterface).mockImplementation(async id =>
      id === 'api-2' ? secondInterface : firstServerState,
    )
    let resolveSave!: (value: ApiInterface) => void
    vi.mocked(interfaceLibraryApi.updateApiInterface).mockImplementation(
      () => new Promise<ApiInterface>(resolve => { resolveSave = resolve }),
    )

    const { client } = renderPage('/asset-library/interfaces/api-1')
    const nameInput = await screen.findByLabelText('接口名称')
    await expandGroup(user, '订单')

    await user.clear(nameInput)
    await user.type(nameInput, '查询订单-已保存')
    await user.click(screen.getByRole('button', { name: '保存接口' }))
    await waitFor(() => expect(interfaceLibraryApi.updateApiInterface).toHaveBeenCalledTimes(1))

    // Switch to api-2 while api-1 save is still in flight, and make a local edit on api-2.
    await user.click(screen.getByRole('button', { name: /PUT.*更新订单/ }))
    const secondNameInput = await screen.findByLabelText('接口名称')
    await waitFor(() => expect(secondNameInput).toHaveValue('更新订单'))
    expect(screen.getByRole('status')).toHaveTextContent('已保存')
    await user.type(secondNameInput, '-草稿')
    expect(secondNameInput).toHaveValue('更新订单-草稿')

    // Late receipt for api-1 arrives: must update api-1 cache without clobbering api-2 editor.
    firstServerState = savedFirst
    resolveSave(savedFirst)
    await waitFor(() => expect(message.success).toHaveBeenCalledWith('接口已保存'))
    expect(screen.getByLabelText('接口名称')).toHaveValue('更新订单-草稿')
    expect(screen.getByLabelText('接口路径')).toHaveValue('/orders/{orderId}/update')
    expect(screen.getByRole('status')).toHaveTextContent('有未保存的修改')
    expect(client.getQueryData<ApiInterface>(['apiInterface', 'project-1', 'api-1'])).toEqual(savedFirst)

    // Navigating back to api-1 displays the saved receipt.
    await user.click(screen.getByRole('button', { name: /GET.*查询订单/ }))
    await waitFor(() => expect(screen.getByLabelText('接口名称')).toHaveValue('查询订单-已保存'))
  })

  it('preserves newer local edits when an in-flight save resolves for the same interface', async () => {
    const user = userEvent.setup()
    const savedFirst: ApiInterface = {
      ...apiInterface,
      name: '查询订单-v1',
      version: 3,
    }
    let resolveSave!: (value: ApiInterface) => void
    vi.mocked(interfaceLibraryApi.updateApiInterface).mockImplementation(
      () => new Promise<ApiInterface>(resolve => { resolveSave = resolve }),
    )

    const { client } = renderPage('/asset-library/interfaces/api-1')
    const nameInput = await screen.findByLabelText('接口名称')
    await user.clear(nameInput)
    await user.type(nameInput, '查询订单-v1')
    await user.click(screen.getByRole('button', { name: '保存接口' }))
    await waitFor(() => expect(interfaceLibraryApi.updateApiInterface).toHaveBeenCalledTimes(1))

    // Continue editing while save is in flight.
    await user.type(nameInput, '-继续编辑')
    expect(nameInput).toHaveValue('查询订单-v1-继续编辑')

    resolveSave(savedFirst)
    await waitFor(() => expect(message.success).toHaveBeenCalledWith('接口已保存'))
    expect(client.getQueryData<ApiInterface>(['apiInterface', 'project-1', 'api-1'])).toEqual(savedFirst)
    expect(screen.getByLabelText('接口名称')).toHaveValue('查询订单-v1-继续编辑')
    expect(screen.getByRole('status')).toHaveTextContent('有未保存的修改')
  })

  it('does not navigate away or overwrite an existing interface when a late create receipt arrives', async () => {
    const user = userEvent.setup()
    const createdInterface: ApiInterface = {
      ...apiInterface,
      interfaceId: 'api-created',
      name: '新建订单',
      path: '/orders',
    }
    let resolveCreate!: (value: ApiInterface) => void
    vi.mocked(interfaceLibraryApi.createApiInterface).mockImplementation(
      () => new Promise<ApiInterface>(resolve => { resolveCreate = resolve }),
    )

    const { client } = renderPage('/asset-library/interfaces/new?softwareRepositoryId=app-1')
    await user.type(await screen.findByLabelText('接口名称'), '新建订单')
    await user.type(screen.getByLabelText('接口路径'), '/orders')
    await expandGroup(user, '订单')
    await user.click(screen.getByRole('button', { name: '创建接口' }))
    await waitFor(() => expect(interfaceLibraryApi.createApiInterface).toHaveBeenCalledTimes(1))

    // Switch to existing api-1 before create resolves.
    await user.click(screen.getByRole('button', { name: /GET.*查询订单/ }))
    await waitFor(() => expect(screen.getByLabelText('接口名称')).toHaveValue('查询订单'))

    resolveCreate(createdInterface)
    await waitFor(() => expect(message.success).toHaveBeenCalledWith('接口已创建'))
    expect(client.getQueryData<ApiInterface>(['apiInterface', 'project-1', 'api-created'])).toEqual(createdInterface)
    expect(screen.getByLabelText('接口名称')).toHaveValue('查询订单')
    expect(screen.getByLabelText('接口路径')).toHaveValue('/orders/{orderId}')
  })

  it('freezes save and delete variables while offline so resuming after switching to cached B targets A', async () => {
    const user = userEvent.setup()
    const secondInterface: ApiInterface = {
      ...apiInterface,
      interfaceId: 'api-2',
      name: '更新订单',
      method: 'PUT',
      path: '/orders/{orderId}/update',
      tags: ['订单'],
    }
    const savedFirst: ApiInterface = {
      ...apiInterface,
      name: '查询订单-离线提交',
      version: 3,
    }
    const treeItems = [apiInterface as ApiInterfaceListItem, secondInterface as ApiInterfaceListItem]
    vi.mocked(interfaceLibraryApi.getSoftwareRepositoryApiInterfaces).mockResolvedValue(
      Object.assign([...treeItems], { items: treeItems, total: treeItems.length }),
    )
    vi.mocked(interfaceLibraryApi.getApiInterface).mockImplementation(async id =>
      id === 'api-2' ? secondInterface : apiInterface,
    )
    vi.mocked(interfaceLibraryApi.updateApiInterface).mockResolvedValue(savedFirst)

    const { client } = renderPage('/asset-library/interfaces/api-1')
    client.setQueryData(['apiInterface', 'project-1', 'api-2'], secondInterface)
    const nameInput = await screen.findByLabelText('接口名称')
    await expandGroup(user, '订单')

    await user.clear(nameInput)
    await user.type(nameInput, '查询订单-离线提交')

    // Go offline before clicking Save: status shows pending immediately and queues frozen variables.
    act(() => onlineManager.setOnline(false))
    await user.click(screen.getByRole('button', { name: '保存接口' }))
    expect(screen.getByRole('status')).toHaveTextContent('保存中…')
    expect(interfaceLibraryApi.updateApiInterface).not.toHaveBeenCalled()

    // Switch to cached api-2 while offline; api-2 is not marked saving.
    await user.click(screen.getByRole('button', { name: /PUT.*更新订单/ }))
    await waitFor(() => expect(screen.getByLabelText('接口名称')).toHaveValue('更新订单'))
    expect(screen.getByRole('status')).toHaveTextContent('已保存')

    // Reconnect: paused mutation writes api-1 with api-1's frozen payload, leaving api-2 intact.
    act(() => onlineManager.setOnline(true))
    await waitFor(() => expect(interfaceLibraryApi.updateApiInterface).toHaveBeenCalledTimes(1))
    expect(interfaceLibraryApi.updateApiInterface).toHaveBeenCalledWith(
      'api-1',
      expect.objectContaining({ name: '查询订单-离线提交', path: '/orders/{orderId}' }),
    )
    expect(screen.getByLabelText('接口名称')).toHaveValue('更新订单')
    expect(client.getQueryData<ApiInterface>(['apiInterface', 'project-1', 'api-1'])).toEqual(savedFirst)

    // Offline delete queued on api-1 then switch to cached api-2 must still delete api-1, not api-2.
    await user.click(screen.getByRole('button', { name: /GET.*查询订单/ }))
    await waitFor(() => expect(screen.getByLabelText('接口名称')).toHaveValue('查询订单-离线提交'))
    act(() => onlineManager.setOnline(false))
    await user.click(screen.getByRole('button', { name: '删除接口' }))
    const dialog = dialogOf(await screen.findByText(/确定删除「查询订单-离线提交」吗/))
    await user.click(within(dialog).getByRole('button', { name: /^删\s*除$/ }))
    expect(interfaceLibraryApi.deleteApiInterface).not.toHaveBeenCalled()

    await user.click(screen.getByRole('button', { name: /PUT.*更新订单/ }))
    await waitFor(() => expect(screen.getByLabelText('接口名称')).toHaveValue('更新订单'))

    act(() => onlineManager.setOnline(true))
    await waitFor(() => expect(interfaceLibraryApi.deleteApiInterface).toHaveBeenCalledWith('api-1'))
    expect(screen.getByTestId('location-probe')).toHaveTextContent('/asset-library/interfaces/api-2')
  })

  it('locks editor inputs while create is in flight and ignores late navigation after unmount', async () => {
    const user = userEvent.setup()
    const createdInterface: ApiInterface = {
      ...apiInterface,
      interfaceId: 'api-created',
      name: '新建订单',
      path: '/orders',
    }
    let resolveCreate!: (value: ApiInterface) => void
    vi.mocked(interfaceLibraryApi.createApiInterface).mockImplementation(
      () => new Promise<ApiInterface>(resolve => { resolveCreate = resolve }),
    )

    renderPage('/asset-library/interfaces/new?softwareRepositoryId=app-1')
    const nameInput = await screen.findByLabelText('接口名称')
    await user.type(nameInput, '新建订单')
    await user.type(screen.getByLabelText('接口路径'), '/orders')
    await user.click(screen.getByRole('button', { name: '创建接口' }))

    await waitFor(() => expect(screen.getByLabelText('接口名称')).toBeDisabled())
    expect(screen.getByLabelText('接口路径')).toBeDisabled()

    // Navigate away so InterfaceDetailPage unmounts before create resolves.
    await user.click(screen.getByRole('button', { name: '离开接口详情' }))
    expect(await screen.findByText('其他页面占位')).toBeInTheDocument()

    resolveCreate(createdInterface)
    await waitFor(() => expect(message.success).toHaveBeenCalledWith('接口已创建'))
    expect(screen.getByTestId('location-probe')).toHaveTextContent('/outside')
    expect(screen.getByText('其他页面占位')).toBeInTheDocument()
  })

  it('does not let a stale detail GET started during save roll back the saved interface', async () => {
    const user = userEvent.setup()
    const savedFirst: ApiInterface = {
      ...apiInterface,
      name: '查询订单-v3',
      version: 3,
      updatedAt: '2026-11-12T10:10:00',
    }
    let resolveSave!: (value: ApiInterface) => void
    vi.mocked(interfaceLibraryApi.updateApiInterface).mockImplementation(
      () => new Promise<ApiInterface>(resolve => { resolveSave = resolve }),
    )

    const { client } = renderPage('/asset-library/interfaces/api-1')
    const nameInput = await screen.findByLabelText('接口名称')
    await user.clear(nameInput)
    await user.type(nameInput, '查询订单-v3')
    await user.click(screen.getByRole('button', { name: '保存接口' }))
    await waitFor(() => expect(interfaceLibraryApi.updateApiInterface).toHaveBeenCalledTimes(1))

    // Trigger a competing detail GET while PATCH is in flight.
    let resolveStaleGet!: (value: ApiInterface) => void
    vi.mocked(interfaceLibraryApi.getApiInterface).mockImplementationOnce(
      () => new Promise<ApiInterface>(resolve => { resolveStaleGet = resolve }),
    )
    await user.click(screen.getByRole('button', { name: '刷新接口' }))
    await waitFor(() => expect(resolveStaleGet).toBeTypeOf('function'))

    // PATCH settles first with v3, then the stale GET resolves with old v2.
    resolveSave(savedFirst)
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('已保存'))
    expect(screen.getByLabelText('接口名称')).toHaveValue('查询订单-v3')

    await act(async () => {
      resolveStaleGet(apiInterface)
      await Promise.resolve()
    })

    expect(screen.getByLabelText('接口名称')).toHaveValue('查询订单-v3')
    expect(client.getQueryData<ApiInterface>(['apiInterface', 'project-1', 'api-1'])).toEqual(savedFirst)
  })

  it('single-flights writes per interface across A->B->A, unmount/remount, and offline queue while keeping B writable', async () => {
    const user = userEvent.setup()
    const secondInterface: ApiInterface = {
      ...apiInterface,
      interfaceId: 'api-2',
      name: '更新订单',
      method: 'PUT',
      path: '/orders/{orderId}/update',
      tags: ['订单'],
    }
    const savedA1: ApiInterface = { ...apiInterface, name: '查询订单-一', version: 3 }
    const savedA2: ApiInterface = { ...apiInterface, name: '查询订单-二', version: 4 }
    const savedB: ApiInterface = { ...secondInterface, name: '更新订单-并行', version: 3 }
    const treeItems = [apiInterface as ApiInterfaceListItem, secondInterface as ApiInterfaceListItem]
    vi.mocked(interfaceLibraryApi.getSoftwareRepositoryApiInterfaces).mockResolvedValue(
      Object.assign([...treeItems], { items: treeItems, total: treeItems.length }),
    )
    let serverA = apiInterface
    let serverB = secondInterface
    vi.mocked(interfaceLibraryApi.getApiInterface).mockImplementation(async id =>
      id === 'api-2' ? serverB : serverA,
    )
    let resolveSaveA1!: (value: ApiInterface) => void
    vi.mocked(interfaceLibraryApi.updateApiInterface).mockImplementation((id, payload) => {
      if (id === 'api-2') {
        serverB = { ...savedB, name: payload.name ?? savedB.name }
        return Promise.resolve(serverB)
      }
      if (payload.name === '查询订单-一') {
        return new Promise<ApiInterface>(resolve => { resolveSaveA1 = resolve })
      }
      return Promise.resolve(savedA2)
    })

    const { client } = renderPage('/asset-library/interfaces/api-1')
    client.setQueryData(['apiInterface', 'project-1', 'api-2'], secondInterface)
    const nameInput = await screen.findByLabelText('接口名称')
    await expandGroup(user, '订单')

    await user.clear(nameInput)
    await user.type(nameInput, '查询订单-一')
    await user.click(screen.getByRole('button', { name: '保存接口' }))
    await waitFor(() => expect(interfaceLibraryApi.updateApiInterface).toHaveBeenCalledTimes(1))

    // Switch to B while A is still saving: B remains writable and saves independently.
    await user.click(screen.getByRole('button', { name: /PUT.*更新订单/ }))
    const bName = await screen.findByLabelText('接口名称')
    await waitFor(() => expect(bName).toHaveValue('更新订单'))
    expect(screen.getByRole('button', { name: '保存接口' })).toBeEnabled()
    expect(screen.getByRole('button', { name: '删除接口' })).toBeEnabled()
    await user.clear(bName)
    await user.type(bName, '更新订单-并行')
    await user.click(screen.getByRole('button', { name: '保存接口' }))
    await waitFor(() =>
      expect(interfaceLibraryApi.updateApiInterface).toHaveBeenCalledWith(
        'api-2',
        expect.objectContaining({ name: '更新订单-并行' }),
      ),
    )

    // Switch back to A (A->B->A): save & delete stay locked so an overlapping write cannot race saveA1.
    await user.click(screen.getByRole('button', { name: /GET.*查询订单/ }))
    await waitFor(() => expect(screen.getByLabelText('接口名称')).toHaveValue('查询订单'))
    expect(screen.getByRole('status')).toHaveTextContent('保存中…')
    expect(screen.getByRole('button', { name: '保存接口' })).toBeDisabled()
    expect(screen.getByRole('button', { name: '删除接口' })).toBeDisabled()

    // Unmount and remount A while saveA1 is still in flight: still locked across mounts.
    await user.click(screen.getByRole('button', { name: '离开接口详情' }))
    expect(await screen.findByText('其他页面占位')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '回到接口A' }))
    await waitFor(() => expect(screen.getByLabelText('接口名称')).toHaveValue('查询订单'))
    expect(screen.getByRole('button', { name: '保存接口' })).toBeDisabled()
    expect(screen.getByRole('button', { name: '删除接口' })).toBeDisabled()

    // Resolve saveA1: A refreshes to savedA1 and unlocks for the next sequential write.
    serverA = savedA1
    resolveSaveA1(savedA1)
    await waitFor(() => expect(screen.getByLabelText('接口名称')).toHaveValue('查询订单-一'))
    await waitFor(() => expect(screen.getByRole('button', { name: '保存接口' })).toBeEnabled())
    expect(screen.getByRole('button', { name: '删除接口' })).toBeEnabled()

    // Offline queued save on A -> B -> A also keeps A locked until reconnected & settled.
    await user.clear(screen.getByLabelText('接口名称'))
    await user.type(screen.getByLabelText('接口名称'), '查询订单-二')
    act(() => onlineManager.setOnline(false))
    await user.click(screen.getByRole('button', { name: '保存接口' }))
    expect(screen.getByRole('button', { name: '保存接口' })).toBeDisabled()
    expect(screen.getByRole('button', { name: '删除接口' })).toBeDisabled()

    await expandGroup(user, '订单')
    await user.click(screen.getByRole('button', { name: /PUT.*更新订单/ }))
    await waitFor(() => expect(screen.getByLabelText('接口名称')).toHaveValue('更新订单-并行'))
    expect(screen.getByRole('button', { name: '保存接口' })).toBeEnabled()

    await user.click(screen.getByRole('button', { name: /GET.*查询订单/ }))
    await waitFor(() => expect(screen.getByLabelText('接口名称')).toHaveValue('查询订单-一'))
    expect(screen.getByRole('button', { name: '保存接口' })).toBeDisabled()
    expect(screen.getByRole('button', { name: '删除接口' })).toBeDisabled()

    serverA = savedA2
    act(() => onlineManager.setOnline(true))
    await waitFor(() => expect(screen.getByLabelText('接口名称')).toHaveValue('查询订单-二'))
    await waitFor(() => expect(screen.getByRole('button', { name: '保存接口' })).toBeEnabled())

    // Offline queued delete on A -> B -> A also keeps A's save & delete locked while B stays writable.
    act(() => onlineManager.setOnline(false))
    await user.click(screen.getByRole('button', { name: '删除接口' }))
    const deleteDialog = dialogOf(await screen.findByText(/确定删除「查询订单-二」吗/))
    await user.click(within(deleteDialog).getByRole('button', { name: /^删\s*除$/ }))
    expect(interfaceLibraryApi.deleteApiInterface).not.toHaveBeenCalled()

    await user.click(screen.getByRole('button', { name: /PUT.*更新订单/ }))
    await waitFor(() => expect(screen.getByLabelText('接口名称')).toHaveValue('更新订单-并行'))
    expect(screen.getByRole('button', { name: '保存接口' })).toBeEnabled()

    await user.click(screen.getByRole('button', { name: /GET.*查询订单/ }))
    await waitFor(() => expect(screen.getByLabelText('接口名称')).toHaveValue('查询订单-二'))
    expect(screen.getByRole('button', { name: '保存接口' })).toBeDisabled()
    expect(screen.getByRole('button', { name: '删除接口' })).toBeDisabled()

    act(() => onlineManager.setOnline(true))
    await waitFor(() => expect(interfaceLibraryApi.deleteApiInterface).toHaveBeenCalledWith('api-1'))
  })

  it('keeps newer GET v4 in both cache and editor when an older PATCH v3 receipt arrives late', async () => {
    const user = userEvent.setup()
    const staleV3: ApiInterface = {
      ...apiInterface,
      name: '查询订单-旧v3',
      version: 3,
      updatedAt: '2026-11-12T10:05:00',
    }
    const newerV4: ApiInterface = {
      ...apiInterface,
      name: '查询订单-远端v4',
      version: 4,
      updatedAt: '2026-11-12T10:15:00',
    }
    let resolvePatchV3!: (value: ApiInterface) => void
    vi.mocked(interfaceLibraryApi.updateApiInterface).mockImplementationOnce(
      () => new Promise<ApiInterface>(resolve => { resolvePatchV3 = resolve }),
    )

    const { client } = renderPage('/asset-library/interfaces/api-1')
    const nameInput = await screen.findByLabelText('接口名称')
    await user.clear(nameInput)
    await user.type(nameInput, '查询订单-旧v3')
    await user.click(screen.getByRole('button', { name: '保存接口' }))
    await waitFor(() => expect(interfaceLibraryApi.updateApiInterface).toHaveBeenCalledTimes(1))

    // Refresh resolves first with newer v4 while PATCH v3 is still in flight.
    vi.mocked(interfaceLibraryApi.getApiInterface).mockResolvedValueOnce(newerV4)
    await user.click(screen.getByRole('button', { name: '刷新接口' }))
    await waitFor(() =>
      expect(client.getQueryData<ApiInterface>(['apiInterface', 'project-1', 'api-1'])).toEqual(newerV4),
    )

    // Older PATCH v3 arrives after GET v4: neither cache nor editor/appliedVersion may roll back to v3.
    resolvePatchV3(staleV3)
    await waitFor(() => expect(message.success).toHaveBeenCalledWith('接口已保存'))
    expect(client.getQueryData<ApiInterface>(['apiInterface', 'project-1', 'api-1'])).toEqual(newerV4)
    expect(screen.getByLabelText('接口名称')).toHaveValue('查询订单-远端v4')
    expect(screen.getByRole('status')).toHaveTextContent('已保存')

    // Even a subsequent stale GET v3 cannot roll back the shared cache or the applied v4 snapshot.
    const callsBeforeStaleRefresh = vi.mocked(interfaceLibraryApi.getApiInterface).mock.calls.length
    vi.mocked(interfaceLibraryApi.getApiInterface).mockResolvedValueOnce(staleV3)
    await user.click(screen.getByRole('button', { name: '刷新接口' }))
    await waitFor(() =>
      expect(interfaceLibraryApi.getApiInterface).toHaveBeenCalledTimes(callsBeforeStaleRefresh + 1),
    )
    expect(client.getQueryData<ApiInterface>(['apiInterface', 'project-1', 'api-1'])).toEqual(newerV4)
    expect(screen.getByLabelText('接口名称')).toHaveValue('查询订单-远端v4')

    // Reopening offline reads the preserved v4 from the shared cache instead of stale v3.
    act(() => onlineManager.setOnline(false))
    await user.click(screen.getByRole('button', { name: '离开接口详情' }))
    expect(await screen.findByText('其他页面占位')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '回到接口A' }))
    await waitFor(() => expect(screen.getByLabelText('接口名称')).toHaveValue('查询订单-远端v4'))
    expect(client.getQueryData<ApiInterface>(['apiInterface', 'project-1', 'api-1'])).toEqual(newerV4)
  })

  it('preserves newer local edits without rolling back appliedVersion when GET v4 precedes old PATCH v3', async () => {
    const user = userEvent.setup()
    const staleV3: ApiInterface = { ...apiInterface, name: '查询订单-旧v3', version: 3 }
    const newerV4: ApiInterface = { ...apiInterface, name: '查询订单-远端v4', version: 4 }
    let resolvePatchV3!: (value: ApiInterface) => void
    vi.mocked(interfaceLibraryApi.updateApiInterface).mockImplementationOnce(
      () => new Promise<ApiInterface>(resolve => { resolvePatchV3 = resolve }),
    )

    const { client } = renderPage('/asset-library/interfaces/api-1')
    const nameInput = await screen.findByLabelText('接口名称')
    await user.clear(nameInput)
    await user.type(nameInput, '查询订单-旧v3')
    await user.click(screen.getByRole('button', { name: '保存接口' }))
    await waitFor(() => expect(interfaceLibraryApi.updateApiInterface).toHaveBeenCalledTimes(1))

    // User keeps editing locally while PATCH v3 is in flight, and GET v4 also lands.
    await user.type(nameInput, '-本地新草稿')
    vi.mocked(interfaceLibraryApi.getApiInterface).mockResolvedValueOnce(newerV4)
    await user.click(screen.getByRole('button', { name: '刷新接口' }))
    await waitFor(() =>
      expect(client.getQueryData<ApiInterface>(['apiInterface', 'project-1', 'api-1'])).toEqual(newerV4),
    )

    resolvePatchV3(staleV3)
    await waitFor(() => expect(message.success).toHaveBeenCalledWith('接口已保存'))
    expect(client.getQueryData<ApiInterface>(['apiInterface', 'project-1', 'api-1'])).toEqual(newerV4)
    expect(screen.getByLabelText('接口名称')).toHaveValue('查询订单-旧v3-本地新草稿')
    expect(screen.getByRole('status')).toHaveTextContent('有未保存的修改')
  })

  it('locks draft inputs in a reopened or remounted session until a prior session save lands so different-field edits do not revert N1 to N0', async () => {
    const user = userEvent.setup()
    const secondInterface: ApiInterface = {
      ...apiInterface,
      interfaceId: 'api-2',
      name: '更新订单',
      method: 'PUT',
      path: '/orders/{orderId}/update',
      tags: ['订单'],
    }
    const savedNameN1: ApiInterface = {
      ...apiInterface,
      name: '查询订单-N1',
      version: 3,
      updatedAt: '2026-11-12T10:05:00',
    }
    const savedPathV4: ApiInterface = {
      ...savedNameN1,
      path: '/v2/orders/{orderId}',
      version: 4,
      updatedAt: '2026-11-12T10:10:00',
    }
    const treeItems = [apiInterface as ApiInterfaceListItem, secondInterface as ApiInterfaceListItem]
    vi.mocked(interfaceLibraryApi.getSoftwareRepositoryApiInterfaces).mockResolvedValue(
      Object.assign([...treeItems], { items: treeItems, total: treeItems.length }),
    )
    let serverA = apiInterface
    vi.mocked(interfaceLibraryApi.getApiInterface).mockImplementation(async id =>
      id === 'api-2' ? secondInterface : serverA,
    )
    let resolveSaveN1!: (value: ApiInterface) => void
    vi.mocked(interfaceLibraryApi.updateApiInterface).mockImplementation((id, payload) => {
      if (id === 'api-2') return Promise.resolve({ ...secondInterface, name: payload.name ?? secondInterface.name, version: 3 })
      if (payload.name === '查询订单-N1' && payload.path === '/orders/{orderId}') {
        return new Promise<ApiInterface>(resolve => { resolveSaveN1 = resolve })
      }
      return Promise.resolve({ ...savedPathV4, name: payload.name ?? savedPathV4.name, path: payload.path ?? savedPathV4.path })
    })

    const { client } = renderPage('/asset-library/interfaces/api-1')
    client.setQueryData(['apiInterface', 'project-1', 'api-2'], secondInterface)
    const nameInput = await screen.findByLabelText('接口名称')
    await expandGroup(user, '订单')

    // Session 1 edits name from N0 -> N1 and submits save.
    await user.clear(nameInput)
    await user.type(nameInput, '查询订单-N1')
    await user.click(screen.getByRole('button', { name: '保存接口' }))
    await waitFor(() => expect(resolveSaveN1).toBeTypeOf('function'))

    // Switch to B: B inputs remain fully editable while A's save is in flight.
    await user.click(screen.getByRole('button', { name: /PUT.*更新订单/ }))
    const bName = await screen.findByLabelText('接口名称')
    await waitFor(() => expect(bName).toHaveValue('更新订单'))
    expect(bName).toBeEnabled()
    expect(screen.getByLabelText('接口路径')).toBeEnabled()

    // Switch back to A (new session while session 1's save is still pending): A's inputs are locked.
    await user.click(screen.getByRole('button', { name: /GET.*查询订单/ }))
    await waitFor(() => expect(screen.getByLabelText('接口名称')).toHaveValue('查询订单'))
    expect(screen.getByLabelText('接口名称')).toBeDisabled()
    expect(screen.getByLabelText('接口路径')).toBeDisabled()

    // Unmount and remount A while session 1's save is still pending: inputs remain locked.
    await user.click(screen.getByRole('button', { name: '离开接口详情' }))
    expect(await screen.findByText('其他页面占位')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '回到接口A' }))
    await waitFor(() => expect(screen.getByLabelText('接口名称')).toHaveValue('查询订单'))
    expect(screen.getByLabelText('接口名称')).toBeDisabled()
    expect(screen.getByLabelText('接口路径')).toBeDisabled()

    // Resolve session 1's save with N1: confirmed N1 lands in the editor and unlocks inputs.
    serverA = savedNameN1
    resolveSaveN1(savedNameN1)
    await waitFor(() => expect(screen.getByLabelText('接口名称')).toHaveValue('查询订单-N1'))
    await waitFor(() => expect(screen.getByLabelText('接口路径')).toBeEnabled())

    // New session edits ONLY the path and saves: full PATCH preserves N1 instead of reverting to N0.
    const pathInput = screen.getByLabelText('接口路径')
    await user.clear(pathInput)
    await user.type(pathInput, '/v2/orders/{{orderId}')
    await user.click(screen.getByRole('button', { name: '保存接口' }))
    await waitFor(() =>
      expect(interfaceLibraryApi.updateApiInterface).toHaveBeenLastCalledWith(
        'api-1',
        expect.objectContaining({
          name: '查询订单-N1',
          path: '/v2/orders/{orderId}',
        }),
      ),
    )
  })

  it('keeps inputs and save locked between cache confirmation / mutation settle and draft apply', async () => {
    const user = userEvent.setup()
    const secondInterface: ApiInterface = {
      ...apiInterface,
      interfaceId: 'api-2',
      name: '更新订单',
      method: 'PUT',
      path: '/orders/{orderId}/update',
      tags: ['订单'],
    }
    const savedNameN1: ApiInterface = {
      ...apiInterface,
      name: '查询订单-N1',
      version: 3,
      updatedAt: '2026-11-12T10:05:00',
    }
    vi.mocked(interfaceLibraryApi.getApiInterface).mockImplementation(async id =>
      id === 'api-2' ? secondInterface : apiInterface,
    )
    let resolveSaveN1!: (value: ApiInterface) => void
    vi.mocked(interfaceLibraryApi.updateApiInterface).mockImplementationOnce(
      () => new Promise<ApiInterface>(resolve => { resolveSaveN1 = resolve }),
    )

    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    clients.push(client)
    seedOwnerProject(client)
    client.setQueryData(['apiInterface', 'project-1', 'api-2'], secondInterface)

    const observedSnapshots: Array<{
      interfaceId?: string
      draftName?: string
      cacheName?: string
      isSaving: boolean
      editLocked: boolean
      saveLocked: boolean
      page: InterfaceDetailPageModel
    }> = []
    const getLatestPage = () => observedSnapshots[observedSnapshots.length - 1]!.page

    function ObservedDetailHarness() {
      const page = useInterfaceDetailPage()
      const navigate = useNavigate()
      const cached = client.getQueryData<ApiInterface>(['apiInterface', 'project-1', page.interfaceId])
      observedSnapshots.push({
        interfaceId: page.interfaceId,
        draftName: page.draft?.name,
        cacheName: cached?.name,
        isSaving: page.isSaving,
        editLocked: page.editLocked,
        saveLocked: page.saveLocked,
        page,
      })
      return (
        <>
          <button type="button" onClick={() => navigate('/asset-library/interfaces/api-1')}>切到A</button>
          <button type="button" onClick={() => navigate('/asset-library/interfaces/api-2')}>切到B</button>
          <InterfaceDetailTopbar page={page} />
          <InterfaceEditorCard page={page} />
        </>
      )
    }

    render(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={['/asset-library/interfaces/api-1']}>
          <Routes>
            <Route path="/asset-library/interfaces/:interfaceId" element={<ObservedDetailHarness />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    )

    // Session 1 edits N0 -> N1 and clicks Save; same-session input stays editable while saving.
    const nameInput = await screen.findByLabelText('接口名称')
    await user.clear(nameInput)
    await user.type(nameInput, '查询订单-N1')
    await user.click(screen.getByRole('button', { name: '保存接口' }))
    await waitFor(() => expect(resolveSaveN1).toBeTypeOf('function'))
    expect(getLatestPage().editLocked).toBe(false)

    // Switch A -> B -> A so session 3 holds stale draft N0 while session 1's save is pending.
    await user.click(screen.getByRole('button', { name: '切到B' }))
    await waitFor(() => expect(screen.getByLabelText('接口名称')).toHaveValue('更新订单'))
    await user.click(screen.getByRole('button', { name: '切到A' }))
    await waitFor(() => expect(screen.getByLabelText('接口名称')).toHaveValue('查询订单'))
    expect(getLatestPage().editLocked).toBe(true)
    expect(getLatestPage().saveLocked).toBe(true)

    // Capture session 3's stale handlers pointing at draft=N0 BEFORE cache confirm & draft apply.
    const stalePage = getLatestPage()
    observedSnapshots.length = 0

    // Phase 1: cache confirms N1 while draft is still N0; stale synchronous edit/save attempts must be blocked.
    await act(async () => {
      client.setQueryData(['apiInterface', 'project-1', 'api-1'], savedNameN1)
      stalePage.changePath('/stale-should-ignore')
      stalePage.submitSave()
      resolveSaveN1(savedNameN1)
    })

    await waitFor(() => expect(screen.getByLabelText('接口名称')).toHaveValue('查询订单-N1'))
    await waitFor(() => expect(getLatestPage().isSaving).toBe(false))

    // No second PATCH with stale N0 was ever fired and path was never mutated.
    expect(interfaceLibraryApi.updateApiInterface).toHaveBeenCalledTimes(1)
    expect(screen.getByLabelText('接口路径')).toHaveValue('/orders/{orderId}')

    // Every observed render on api-1 where cache already had N1 while draft was still N0
    // MUST have had BOTH editLocked and saveLocked true.
    const phase1GapRenders = observedSnapshots.filter(
      snap => snap.interfaceId === 'api-1' && snap.cacheName === '查询订单-N1' && snap.draftName === '查询订单',
    )
    expect(phase1GapRenders.length).toBeGreaterThan(0)
    for (const snap of phase1GapRenders) {
      expect(snap.editLocked).toBe(true)
      expect(snap.saveLocked).toBe(true)
    }

    // Phase 2: isolate zero-pending-mutation gap (isSaving === false) when a newer confirmed v4 hits cache
    // before draft updates from N1 -> v4.
    const confirmedV4: ApiInterface = { ...savedNameN1, name: '查询订单-v4', version: 4 }
    const preV4Page = getLatestPage()
    observedSnapshots.length = 0
    await act(async () => {
      client.setQueryData(['apiInterface', 'project-1', 'api-1'], confirmedV4)
      preV4Page.changePath('/stale-v3-path')
      preV4Page.submitSave()
    })

    await waitFor(() => expect(screen.getByLabelText('接口名称')).toHaveValue('查询订单-v4'))
    expect(interfaceLibraryApi.updateApiInterface).toHaveBeenCalledTimes(1)
    expect(screen.getByLabelText('接口路径')).toHaveValue('/orders/{orderId}')

    const phase2GapRenders = observedSnapshots.filter(
      snap => snap.interfaceId === 'api-1' && snap.cacheName === '查询订单-v4' && snap.draftName === '查询订单-N1',
    )
    expect(phase2GapRenders.length).toBeGreaterThan(0)
    for (const snap of phase2GapRenders) {
      expect(snap.isSaving).toBe(false)
      expect(snap.editLocked).toBe(true)
      expect(snap.saveLocked).toBe(true)
    }
    expect(getLatestPage().editLocked).toBe(false)
    expect(getLatestPage().saveLocked).toBe(false)
  })
})
