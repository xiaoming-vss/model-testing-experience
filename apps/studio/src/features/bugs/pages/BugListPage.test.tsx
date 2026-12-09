import { seedOwnerProject } from '@/test/projectAccess'
import { useWorkbenchStore } from '@/domain/projects/store/workbench.store'
import { useAuthStore } from '@/features/auth/store/auth.store'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { BrowserRouter, MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { api } from '@/services/api'
import { BugListPage } from './BugListPage'

vi.mock('@/shared/utils/feedback', () => ({ message: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/domain/projects/hooks/useSprintFilter', () => ({
  useSprintFilter: () => ({
    sprints: [{ sprintId: 'sprint-1', name: 'V2.3 迭代', status: 'running' }],
    sprintsQuery: { isLoading: false, error: null },
    filterOptions: [
      { label: '全部迭代', value: 'all' },
      { label: 'V2.3 迭代', value: 'sprint-1' },
    ],
    loading: false,
    error: null,
    selectedSprintId: 'sprint-1',
    selectValue: 'sprint-1',
    selectSprint: vi.fn(),
  }),
}))

const bug = {
  id: 37,
  bugId: 'bug-1',
  bugNo: 1,
  projectId: 'project-1',
  title: '登录页崩溃',
  descriptionHtml: '<p>现象</p>',
  status: 'active', confirmed: false, resolution: '',
  severity: 'serious',
  priority: 'high',
  reporterUserId: 'user-1',
  assigneeUserId: 'user-2',
  foundSprintId: 'sprint-1',
  plannedFixSprintId: '',
  requirementId: '',
  requirementName: '',
  sourceOrderId: '',
  sourceEntryId: '',
  sourceCaseId: '',
  sourceOrderName: '',
  sourceCaseTitle: '',
  created_at: '2026-09-27T10:00:00Z',
  updated_at: '2026-09-27T10:00:00Z',
}

function listResponse<T>(items: T[]) {
  return Object.assign([...items], { items, total: items.length })
}

function renderPage(client: QueryClient, initialEntries?: string[]) {
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={initialEntries ?? ['/testing?tab=bugs']}>
        <BugListPage />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  useWorkbenchStore.setState({ activeProjectId: 'project-1' })
  useAuthStore.setState({ user: { userId: 'user-1', name: 'owner' } })
})

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.clearAllMocks()
})

it('列出 Bug 并按服务端筛选与分页取数', async () => {
  const getProjectMembers = vi.spyOn(api, 'getProjectMembers').mockImplementation(async () =>
    listResponse([
      { userId: 'user-1', name: 'owner', role: 'owner' },
      { userId: 'user-2', name: ' tester', role: 'member' },
    ]),
  )
  const getProjectBugs = vi
    .spyOn(api, 'getProjectBugs')
    .mockImplementation(async () => listResponse([bug]))
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  seedOwnerProject(client)
  renderPage(client)

  await screen.findByText('登录页崩溃')
  expect(screen.getByRole('columnheader', { name: 'Bug 标题' })).toBeInTheDocument()
  expect(screen.getByText('#37')).toBeInTheDocument()
  expect(screen.queryByText('BUG-1')).not.toBeInTheDocument()
  expect(screen.getByRole('button', { name: '确认' })).toBeEnabled()
  expect(screen.getByRole('button', { name: '解决' })).toBeEnabled()
  expect(screen.queryByRole('button', { name: /查看|处理|更多/ })).not.toBeInTheDocument()
  expect(getProjectBugs.mock.calls[0][0]).toBe('project-1')
  expect(getProjectBugs.mock.calls[0][1]).toMatchObject({ page: 1, pageSize: 20, sprintId: 'sprint-1', sortBy: 'created_at', sortOrder: 'desc' })
  expect(getProjectMembers).toHaveBeenCalled()

  expect(getProjectBugs.mock.calls[0][1]).toMatchObject({ sprintFilter: 'found' })
  expect(screen.queryByRole('group', { name: '快捷筛选' })).not.toBeInTheDocument()
  expect(screen.queryByRole('combobox', { name: '迭代筛选方式' })).not.toBeInTheDocument()
  client.clear()
})

it('点击列头按服务端排序重新取数', async () => {
  const getProjectBugs = vi.spyOn(api, 'getProjectBugs').mockImplementation(async () => listResponse([bug]))
  vi.spyOn(api, 'getProjectMembers').mockResolvedValue(listResponse([]))
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  seedOwnerProject(client)
  renderPage(client)
  await screen.findByText('登录页崩溃')
  // 严重程度按业务档位升序：致命在前。antd 的排序点击热区是表头内的 column-sorters 容器。
  const header = screen.getByRole('columnheader', { name: /严重程度/ })
  fireEvent.click(header)
  await waitFor(() => expect(getProjectBugs).toHaveBeenLastCalledWith('project-1',
    expect.objectContaining({ sortBy: 'severity', sortOrder: 'asc', page: 1 })))
  client.clear()
})

it('行点击进入 Bug 详情页', async () => {
  vi.spyOn(api, 'getProjectMembers').mockImplementation(async () => listResponse([]))
  vi.spyOn(api, 'getProjectBugs').mockImplementation(async () => listResponse([bug]))
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  seedOwnerProject(client)
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={['/testing?tab=bugs']}>
        <Routes>
          <Route path="/testing" element={<BugListPage />} />
          <Route path="/bugs/:bugId" element={<div>Bug 详情占位</div>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
  await screen.findByText('登录页崩溃')
  await userEvent.click(screen.getByText('登录页崩溃'))
  expect(await screen.findByText('Bug 详情占位')).toBeInTheDocument()
  client.clear()
})

it('点击标题链接只推入一条历史记录，返回一次即可回到列表', async () => {  vi.spyOn(api, 'getProjectMembers').mockResolvedValue(listResponse([]))
  vi.spyOn(api, 'getProjectBugs').mockResolvedValue(listResponse([bug]))
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  seedOwnerProject(client)
  window.history.replaceState(null, '', '/testing?tab=bugs')
  render(
    <QueryClientProvider client={client}>
      <BrowserRouter>
        <Routes>
          <Route path="/testing" element={<BugListPage />} />
          <Route path="/bugs/:bugId" element={<div>Bug 详情占位</div>} />
        </Routes>
      </BrowserRouter>
    </QueryClientProvider>,
  )
  await screen.findByText('登录页崩溃')
  const lengthBefore = window.history.length
  await userEvent.click(screen.getByText('登录页崩溃'))
  expect(await screen.findByText('Bug 详情占位')).toBeInTheDocument()
  expect(window.history.length).toBe(lengthBefore + 1)
  client.clear()
})

it('可以访问第二页并显示服务端总数', async () => {
  vi.spyOn(api, 'getProjectMembers').mockResolvedValue(listResponse([]))
  const getProjectBugs = vi.spyOn(api, 'getProjectBugs').mockImplementation(async (_projectId, filters) =>
    Object.assign(listResponse([{ ...bug, bugId: `bug-${filters?.page}`, title: `第 ${filters?.page} 页问题` }]), { total: 60 }))
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  seedOwnerProject(client)
  renderPage(client)
  await screen.findByText('第 1 页问题')
  await userEvent.click(screen.getByTitle('2'))
  expect(await screen.findByText('第 2 页问题')).toBeInTheDocument()
  expect(screen.getByText('显示第 21 条 - 第 40 条，共 60 条')).toBeInTheDocument()
  expect(getProjectBugs.mock.calls.at(-1)?.[1]).toMatchObject({ page: 2, pageSize: 20 })
  client.clear()
})

it('从列表按当前状态打开处理表单', async () => {
  vi.spyOn(api, 'getProjectMembers').mockResolvedValue(listResponse([]))
  vi.spyOn(api, 'getProjectBugs').mockResolvedValue(listResponse([{ ...bug, status: 'active', confirmed: false }]))
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  seedOwnerProject(client)
  renderPage(client)
  expect(await screen.findByRole('button', { name: '确认' })).toBeEnabled()
  await userEvent.click(screen.getByRole('button', { name: '解决' }))
  expect(await screen.findByText('解决方案')).toBeInTheDocument()
  client.clear()
})

it('点击编辑跳转到详情编辑入口，不再维护独立编辑弹窗', async () => {
  vi.spyOn(api, 'getProjectMembers').mockResolvedValue(listResponse([]))
  vi.spyOn(api, 'getProjectBugs').mockResolvedValue(listResponse([bug]))
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  seedOwnerProject(client)
  function TargetLocation() {
    const location = useLocation()
    return <div>{`详情编辑:${location.pathname}${location.search}`}</div>
  }
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={['/testing?tab=bugs']}>
        <Routes>
          <Route path="/testing" element={<BugListPage />} />
          <Route path="/bugs/:bugId" element={<TargetLocation />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
  expect(await screen.findByRole('button', { name: '编辑' })).toBeEnabled()
  await userEvent.click(screen.getByRole('button', { name: '编辑' }))
  expect(await screen.findByText('详情编辑:/bugs/bug-1?edit=1')).toBeInTheDocument()
  expect(screen.queryByText('编辑 BUG-1')).not.toBeInTheDocument()
  client.clear()
})
