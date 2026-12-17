import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, expect, it, vi } from 'vitest'
import { useAuthStore } from '@/features/auth/store/auth.store'
import { useWorkbenchStore } from '@/domain/projects/store/workbench.store'
import { AppShell } from './AppShell'
import { TestThemeProvider } from '@/test/TestThemeProvider'
import { UNSAVED_NAVIGATION_EVENT } from '@/shared/utils/unsavedChanges'

const clients: QueryClient[] = []
afterEach(() => {
  cleanup()
  clients.splice(0).forEach(client => client.clear())
  vi.restoreAllMocks()
  window.localStorage.removeItem('mtx-pinned-projects')
  useAuthStore.setState({ token: null, user: null })
  useWorkbenchStore.setState({ activeProjectId: undefined, projectModalOpen: false, editingProject: null, projectPanel: null })
})

function mount(role = 'owner', path = '/projects', extraProject = false) {
  useAuthStore.setState({ token: 'test', user: { userId: 'u', name: '用户' } })
  useWorkbenchStore.setState({ activeProjectId: 'p', projectModalOpen: false, editingProject: null, projectPanel: null })
  const project = { projectId: 'p', name: '示例项目', description: '核心业务测试区', role, permissions: role === 'owner' ? ['read', 'write', 'manage'] : ['read'] }
  const secondProject = { projectId: 'p2', name: '另一项目', description: '支付结算回归', role: 'owner', permissions: ['read', 'write', 'manage'] }
  const projects = extraProject ? [project, secondProject] : [project]
  vi.spyOn(globalThis, 'fetch').mockImplementation(async input => {
    const url = new URL(String(input), 'http://localhost')
    const data = url.pathname === '/v1/user' ? { userId: 'u', name: '用户' }
      : url.pathname === '/v1/projects' ? { items: projects, total: projects.length }
        : url.pathname === '/v1/projects/p' ? project
          : url.pathname === '/v1/projects/p2' ? secondProject
            : url.pathname === '/v1/agent-hub/grants' ? { enabled: true, items: [], hasMore: false }
              : { items: [], total: 0 }
    return new Response(JSON.stringify({ code: 0, message: 'ok', data }))
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  clients.push(client)
  render(<QueryClientProvider client={client}><MemoryRouter initialEntries={[path]}><TestThemeProvider><AppShell /></TestThemeProvider></MemoryRouter></QueryClientProvider>)
}

it.each(['项目成员', '项目设置'])('从顶部项目切换器打开%s并关闭，且顶栏不再平铺新建项目按钮', async label => {
  mount()
  const user = userEvent.setup()
  await screen.findByText('请先创建迭代，再添加需求')
  expect(screen.queryByRole('button', { name: label })).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: '新建项目' })).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: '当前项目' }))
  const switcherDialog = await screen.findByRole('dialog', { name: '切换项目' })
  await user.click(within(switcherDialog).getByRole('button', { name: label }))
  const dialogs = await screen.findAllByRole('dialog')
  const overlay = dialogs.find(dialog => within(dialog).queryByText(new RegExp(label)))
  expect(overlay).toBeTruthy()
  await waitFor(() => expect(overlay!).toBeVisible())
  await user.click(within(overlay!).getByRole('button', { name: 'Close' }))
  await waitFor(() => expect(screen.queryByText(new RegExp(`${label} ·|基本信息`))).not.toBeInTheDocument())
  expect(screen.getByRole('link', { name: '迭代与需求' })).toHaveAttribute('aria-current', 'page')
})

it('支持在项目切换器内搜索、置顶并直接打开其他项目的成员管理而不切换当前项目', async () => {
  mount('owner', '/projects', true)
  const user = userEvent.setup()
  await screen.findByText('请先创建迭代，再添加需求')
  await user.click(screen.getByRole('button', { name: '当前项目' }))
  const switcherDialog = await screen.findByRole('dialog', { name: '切换项目' })
  await user.click(within(switcherDialog).getByRole('button', { name: '置顶 另一项目' }))
  expect(within(switcherDialog).getByText('置顶常用 (1)')).toBeInTheDocument()

  const search = within(switcherDialog).getByRole('textbox', { name: '搜索项目' })
  await user.type(search, '支付结算')
  expect(within(switcherDialog).getByText('另一项目')).toBeInTheDocument()
  expect(within(switcherDialog).queryByText('示例项目')).not.toBeInTheDocument()

  await user.click(within(switcherDialog).getByRole('button', { name: '另一项目 项目成员' }))
  await waitFor(() => expect(screen.getByText('项目成员 · 另一项目')).toBeVisible())
  expect(useWorkbenchStore.getState().activeProjectId).toBe('p')
})

it('在非迭代页打开项目设置时不强制跳回 /projects', async () => {
  mount('owner', '/base-services')
  const user = userEvent.setup()
  await waitFor(() => expect(screen.getByRole('button', { name: '当前项目' })).toBeVisible())
  await user.click(screen.getByRole('button', { name: '当前项目' }))
  const switcherDialog = await screen.findByRole('dialog', { name: '切换项目' })
  await user.click(within(switcherDialog).getByRole('button', { name: '项目设置' }))
  expect(await screen.findByText('基本信息')).toBeVisible()
  expect(screen.getByRole('link', { name: '迭代与需求' })).not.toHaveAttribute('aria-current', 'page')
})

it('取消未保存确认时保持当前项目', async () => {
  mount('owner', '/projects', true)
  const user = userEvent.setup()
  await screen.findByText('请先创建迭代，再添加需求')
  const preventLeave = (event: Event) => event.preventDefault()
  window.addEventListener(UNSAVED_NAVIGATION_EVENT, preventLeave)
  try {
    await user.click(screen.getByRole('button', { name: '当前项目' }))
    const switcherDialog = await screen.findByRole('dialog', { name: '切换项目' })
    await user.click(within(switcherDialog).getByText('另一项目'))
    expect(useWorkbenchStore.getState().activeProjectId).toBe('p')
  } finally {
    window.removeEventListener(UNSAVED_NAVIGATION_EVENT, preventLeave)
  }
})

it('只读成员不能打开项目设置', async () => {
  mount('viewer', '/projects')
  const user = userEvent.setup()
  await screen.findByText('请先创建迭代，再添加需求')
  await user.click(screen.getByRole('button', { name: '当前项目' }))
  const switcherDialog = await screen.findByRole('dialog', { name: '切换项目' })
  expect(within(switcherDialog).getByRole('button', { name: '项目设置' })).toBeDisabled()
  expect(within(switcherDialog).getByRole('button', { name: '示例项目 项目设置' })).toBeDisabled()
})

it('旧的 board 地址回到项目页', async () => {
  mount('owner', '/projects/board=requirements')
  await screen.findByText('请先创建迭代，再添加需求')
  expect(screen.getByRole('link', { name: '迭代与需求' })).toHaveAttribute('aria-current', 'page')
})

it('未知地址回到项目页', async () => {
  mount('owner', '/unknown-page')
  await screen.findByText('请先创建迭代，再添加需求')
  expect(screen.getByRole('link', { name: '迭代与需求' })).toHaveAttribute('aria-current', 'page')
})

it('取消未保存确认时不打开新建项目弹窗', async () => {
  mount()
  const user = userEvent.setup()
  await screen.findByText('请先创建迭代，再添加需求')
  const preventLeave = vi.fn((event: Event) => event.preventDefault())
  window.addEventListener(UNSAVED_NAVIGATION_EVENT, preventLeave)
  try {
    await user.click(screen.getByRole('button', { name: '当前项目' }))
    const switcherDialog = await screen.findByRole('dialog', { name: '切换项目' })
    await user.click(within(switcherDialog).getByRole('button', { name: '新建项目' }))
    expect(useWorkbenchStore.getState().projectModalOpen).toBe(false)
    expect(preventLeave).toHaveBeenCalledTimes(1)
  } finally {
    window.removeEventListener(UNSAVED_NAVIGATION_EVENT, preventLeave)
  }
})

it('从顶栏右侧独立入口进入 Agent 接入中心并高亮，头像菜单不再重复展示', async () => {
  mount()
  const user = userEvent.setup()
  await screen.findByText('请先创建迭代，再添加需求')
  const entry = screen.getByRole('button', { name: 'Agent 接入中心' })
  expect(entry).not.toHaveAttribute('aria-current')
  await user.click(entry)
  expect(await screen.findByRole('heading', { name: 'Agent 接入中心' })).toBeVisible()
  expect(entry).toHaveAttribute('aria-current', 'page')
  expect(screen.queryByRole('button', { name: '当前项目' })).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'user' }))
  await waitFor(() => expect(screen.getByRole('menuitem', { name: /个人设置/ })).toBeVisible())
  expect(screen.queryByRole('menuitem', { name: /Agent 接入中心/ })).not.toBeInTheDocument()
})

it('从项目切换器删除其他项目时显示实际目标的名称和编号', async () => {
  mount('owner', '/projects', true)
  const user = userEvent.setup()
  await screen.findByText('请先创建迭代，再添加需求')
  await user.click(screen.getByRole('button', { name: '当前项目' }))
  await user.click(await screen.findByRole('button', { name: '另一项目 项目设置' }))
  const remove = await screen.findByRole('button', { name: '删除项目' })
  await waitFor(() => expect(remove).toBeEnabled())
  await user.click(remove)
  await waitFor(() => expect(screen.getByText('确认删除项目「另一项目」？')).toBeVisible())
  expect(screen.getByText(/项目编号为 p2/)).toBeVisible()
  expect(useWorkbenchStore.getState().activeProjectId).toBe('p')
})
