import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { afterEach, expect, it, vi } from 'vitest'
import { api } from '@/services/api'
import { message } from '@/shared/utils/feedback'
import { seedOwnerProject } from '@/test/projectAccess'
import { listResponse } from '@/test/listResponse'
import { bugsApi } from '../api/bugs.api'
import type { Bug, BugActivity, BugZentaoPush } from '../types'
import { BugDetailPage } from './BugDetailPage'

vi.mock('@/shared/utils/feedback', () => ({
  message: { success: vi.fn(), error: vi.fn(), warning: vi.fn() },
}))

const bug: Bug = {
  id: 37,
  bugId: 'bug-1',
  bugNo: 37,
  projectId: 'project-1',
  title: '登录页崩溃',
  descriptionHtml: '<p>打开登录页后崩溃</p>',
  status: 'active',
  confirmed: false,
  resolution: '',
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
  attachments: [],
  created_at: '2026-09-27T10:00:00Z',
  updated_at: '2026-09-27T10:00:00Z',
}

const activities: BugActivity[] = [{
  activityId: 'activity-1',
  bugId: 'bug-1',
  kind: 'status_change',
  actorUserId: 'user-2',
  action: 'confirm',
  fromStatus: 'active',
  toStatus: 'active',
  content: '已复现',
  detail: { fromConfirmed: false, toConfirmed: true },
  created_at: '2026-09-27T10:05:00Z',
}, {
  activityId: 'activity-2',
  bugId: 'bug-1',
  kind: 'comment',
  actorUserId: 'user-1',
  action: 'comment',
  fromStatus: 'active',
  toStatus: 'active',
  content: '补充复现环境',
  detail: {},
  created_at: '2026-09-27T10:10:00Z',
}]

const project = {
  projectId: 'project-1',
  name: '测试项目',
  role: 'owner' as const,
  permissions: ['read', 'write', 'execute', 'bug_handle'] as const,
}

const zentaoPush: BugZentaoPush = {
  status: 'not_pushed',
  ready: false,
  reason: '尚未配置禅道目标',
  remoteBugId: null,
  target: {},
  errorMessage: '',
  actorUserId: '',
  updatedAt: null,
  warnings: [],
}

function LocationProbe() {
  const location = useLocation()
  return <span data-testid="location-probe">{`${location.pathname}${location.search}`}</span>
}

function SwitchToBugTwoButton() {
  const navigate = useNavigate()
  return <button type="button" onClick={() => navigate('/bugs/bug-2?edit=1')}>切到第二个Bug编辑</button>
}

function renderPage(client: QueryClient, initialEntry = '/bugs/bug-1') {
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[initialEntry]}>
        <LocationProbe />
        <SwitchToBugTwoButton />
        <Routes>
          <Route path="/bugs/:bugId" element={<BugDetailPage />} />
          <Route path="/testing" element={<div>Bug 列表占位</div>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

function mockDetailQueries() {
  vi.spyOn(api, 'getBug').mockResolvedValue(bug)
  vi.spyOn(api, 'getBugActivities').mockResolvedValue(listResponse(activities))
  vi.spyOn(api, 'getProject').mockResolvedValue({
    ...project,
    permissions: [...project.permissions],
  })
  vi.spyOn(api, 'getProjectMembers').mockResolvedValue(listResponse([
    { userId: 'user-1', name: '张三', role: 'owner' as const },
    { userId: 'user-2', name: '李四', role: 'member' as const },
  ]))
  const getSprints = vi.spyOn(api, 'getSprints').mockResolvedValue(listResponse([
    { sprintId: 'sprint-1', name: 'V2.3 迭代', status: 'running' as const },
  ]))
  vi.spyOn(bugsApi, 'getBugZentaoPush').mockResolvedValue(zentaoPush)
  return { getSprints }
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.clearAllMocks()
})

it('渲染 Bug 字段、描述、处理记录和关联上下文', async () => {
  const { getSprints } = mockDetailQueries()
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  seedOwnerProject(client)
  renderPage(client)

  expect(await screen.findByRole('heading', { name: '登录页崩溃', level: 1 })).toBeInTheDocument()
  await waitFor(() => expect(getSprints).toHaveBeenCalledWith('project-1'))
  expect(await screen.findByText('V2.3 迭代')).toBeInTheDocument()
  expect(screen.getByText('BUG-37')).toBeInTheDocument()
  expect(screen.getByText('激活 · 未确认')).toBeInTheDocument()
  expect(screen.getByText('打开登录页后崩溃')).toBeInTheDocument()
  expect(screen.getByText('严重')).toBeInTheDocument()
  expect(screen.getByText('高')).toBeInTheDocument()
  expect(screen.getByText('已复现')).toBeInTheDocument()
  expect(screen.getByText('补充复现环境')).toBeInTheDocument()
  expect(screen.getByText('未关联需求')).toBeInTheDocument()
  expect(await screen.findByText('尚未推送')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: '编辑 Bug' })).toBeInTheDocument()
  client.clear()
})

it('提交评论并清空输入框', async () => {
  const { getSprints } = mockDetailQueries()
  const commentBug = vi.spyOn(api, 'commentBug').mockResolvedValue({})
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  seedOwnerProject(client)
  renderPage(client)

  const input = await screen.findByLabelText('评论输入框')
  await waitFor(() => expect(getSprints).toHaveBeenCalledWith('project-1'))
  await screen.findByText('V2.3 迭代')
  await waitFor(() => expect(input).toBeEnabled())
  await userEvent.type(input, '补充了浏览器版本')
  await waitFor(() => expect(screen.getByRole('button', { name: '发送评论' })).toBeEnabled())
  await userEvent.click(screen.getByRole('button', { name: '发送评论' }))

  await waitFor(() => expect(commentBug).toHaveBeenCalledWith('bug-1', '补充了浏览器版本'))
  await waitFor(() => expect(message.success).toHaveBeenCalledWith('评论已发送'))
  expect(input).toHaveValue('')
  client.clear()
})

it('通过 ?edit=1 直接进入页内编辑视图，支持移除已有附件并在退出时清理查询参数', async () => {
  mockDetailQueries()
  vi.spyOn(api, 'getBug').mockResolvedValue({
    ...bug,
    attachments: [{ fileId: 'file-1', filename: 'crash.log', size: 128, contentType: 'text/plain' }],
  })
  vi.spyOn(api, 'getProjects').mockResolvedValue(listResponse([]))
  const updateBug = vi.spyOn(api, 'updateBug').mockResolvedValue({ ...bug, attachments: [] })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  seedOwnerProject(client)
  renderPage(client, '/bugs/bug-1?edit=1')

  expect(await screen.findByRole('textbox', { name: '标题' })).toHaveValue('登录页崩溃')
  expect(screen.getByText('crash.log')).toBeInTheDocument()
  await userEvent.click(await screen.findByTitle('Remove file'))
  await waitFor(() => expect(screen.queryByText('crash.log')).not.toBeInTheDocument(), { timeout: 4000 })
  await userEvent.click(screen.getByRole('button', { name: '保存修改' }))

  await waitFor(() =>
    expect(updateBug).toHaveBeenCalledWith('bug-1', expect.objectContaining({
      removedAttachmentFileIds: ['file-1'],
    })),
  )
  await waitFor(() => expect(screen.getByTestId('location-probe').textContent).toBe('/bugs/bug-1'))
  expect(await screen.findByRole('heading', { name: '登录页崩溃', level: 1 })).toBeInTheDocument()
  client.clear()
})

it('无写权限成员访问 ?edit=1 时保持只读详情视图', async () => {
  mockDetailQueries()
  const viewerProject = {
    projectId: 'project-1',
    name: '测试项目',
    role: 'viewer' as const,
    permissions: ['read' as const],
  }
  vi.spyOn(api, 'getProject').mockResolvedValue(viewerProject)
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  client.setQueryData(['projectAccess', 'project-1'], viewerProject)
  renderPage(client, '/bugs/bug-1?edit=1')

  expect(await screen.findByRole('heading', { name: '登录页崩溃', level: 1 })).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: '保存修改' })).not.toBeInTheDocument()
  client.clear()
})

it('详情入口编辑时取消离开受保护，且旧编辑会话的迟到保存回执不会关闭新会话', async () => {
  mockDetailQueries()
  const secondBug: Bug = {
    ...bug,
    id: 38,
    bugId: 'bug-2',
    bugNo: 38,
    title: '导出报表超时',
    attachments: [],
  }
  vi.spyOn(api, 'getBug').mockImplementation(async (id) => (id === 'bug-2' ? secondBug : {
    ...bug,
    attachments: [{ fileId: 'file-1', filename: 'crash.log', size: 128, contentType: 'text/plain' }],
  }))
  vi.spyOn(api, 'getProjects').mockResolvedValue(listResponse([]))
  const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true)
  let resolveSave!: (value: Bug) => void
  const updateBug = vi.spyOn(api, 'updateBug').mockImplementation(
    () => new Promise<Bug>((resolve) => { resolveSave = resolve }),
  )
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  seedOwnerProject(client)
  renderPage(client, '/bugs/bug-1')

  await userEvent.click(await screen.findByRole('button', { name: '编辑 Bug' }))
  expect(await screen.findByRole('textbox', { name: '标题' })).toHaveValue('登录页崩溃')

  // Remove attachment, cancel once (rejected) then cancel again (confirmed): returns to read-only detail.
  await userEvent.click(await screen.findByTitle('Remove file'))
  await waitFor(() => expect(screen.queryByText('crash.log')).not.toBeInTheDocument(), { timeout: 4000 })
  await userEvent.click(screen.getByRole('button', { name: '取 消' }))
  expect(screen.getByRole('button', { name: '保存修改' })).toBeInTheDocument()
  await userEvent.click(screen.getByRole('button', { name: '取 消' }))
  expect(confirm).toHaveBeenCalledTimes(2)
  expect(await screen.findByRole('heading', { name: '登录页崩溃', level: 1 })).toBeInTheDocument()
  expect(updateBug).not.toHaveBeenCalled()

  // Re-enter edit, start saving bug-1, then switch to bug-2?edit=1 before bug-1's save resolves.
  await userEvent.click(screen.getByRole('button', { name: '编辑 Bug' }))
  const titleInput = await screen.findByRole('textbox', { name: '标题' })
  await userEvent.type(titleInput, '-修复中')
  await userEvent.click(screen.getByRole('button', { name: '保存修改' }))
  await waitFor(() => expect(updateBug).toHaveBeenCalledTimes(1))

  await userEvent.click(screen.getByRole('button', { name: '切到第二个Bug编辑' }))
  expect(await screen.findByRole('textbox', { name: '标题' })).toHaveValue('导出报表超时')
  expect(screen.getByTestId('location-probe').textContent).toBe('/bugs/bug-2?edit=1')

  resolveSave({ ...bug, title: '登录页崩溃-修复中' })
  await waitFor(() => expect(message.success).toHaveBeenCalledWith('Bug 已更新'))
  // Bug-2's active edit session and query param remain open.
  expect(screen.getByRole('textbox', { name: '标题' })).toHaveValue('导出报表超时')
  expect(screen.getByTestId('location-probe').textContent).toBe('/bugs/bug-2?edit=1')
  client.clear()
})
