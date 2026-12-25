import { Popconfirm } from 'antd'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, expect, it, vi } from 'vitest'
import { ProjectMembersModal } from './ProjectMembersModal'
import { ProjectActionButton } from '@/domain/projects/components/ProjectActionButton'
import { ProjectAccessScope } from '@/domain/projects/components/ProjectAccessScope'
import { useWorkbenchStore } from '@/domain/projects/store/workbench.store'
import type { ProjectRole } from '@/domain/projects/types'

const clients: QueryClient[] = []
afterEach(() => { cleanup(); useWorkbenchStore.setState({ activeProjectId: undefined }); clients.splice(0).forEach(c => c.clear()); vi.restoreAllMocks() })
function response(data: unknown, status = 200) { return new Response(JSON.stringify({ code: status === 200 ? 0 : status, message: status === 200 ? 'ok' : '用户名不存在', data }), { status }) }
const permissions = { owner: ['read', 'write', 'execute', 'review', 'manage'], member: ['read', 'write', 'execute', 'review'], viewer: ['read'], developer: ['project_read', 'bug_read', 'bug_handle'] }
function harness(element: React.ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  clients.push(client)
  render(<QueryClientProvider client={client}><MemoryRouter>{element}</MemoryRouter></QueryClientProvider>)
  return client
}
it.each(['owner', 'member', 'viewer'] as const)('%s 按服务器能力控制操作；其他项目的权限互不影响', async role => {
  vi.spyOn(globalThis, 'fetch').mockImplementation(async input => response({ projectId: String(input).endsWith('/other') ? 'other' : 'p', role, permissions: String(input).endsWith('/other') ? [] : permissions[role] }))
  harness(<><ProjectActionButton projectId="p" action="write">保存</ProjectActionButton><ProjectActionButton projectId="p" action="manage">管理绑定</ProjectActionButton><ProjectActionButton projectId="other" action="write">其他项目保存</ProjectActionButton></>)
  await waitFor(() => expect(screen.getByRole('button', { name: /^保\s*存$/ }).hasAttribute('disabled')).toBe(role === 'viewer'))
  await waitFor(() => expect(screen.getByText('管理绑定').closest('button')?.disabled).toBe(role !== 'owner'))
  expect(screen.getByText('其他项目保存').closest('button')).toBeDisabled()
})
it('所有者可添加开发成员，并在转移后失去管理入口', async () => {
  let role: ProjectRole = 'owner'
  const members = [{ userId: 'owner', name: '自己', email: 'owner@example.test', role: 'owner' }, { userId: 'u2', name: '同事', role: 'member' }]
  const requests: { path: string; method?: string; body: unknown }[] = []
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const path = String(input)
    requests.push({ path, method: init?.method, body: init?.body ? JSON.parse(String(init.body)) : null })
    if (path.endsWith('/transfer-ownership')) { role = 'member'; return response({}) }
    if (path.endsWith('/auth/config')) return response({ ldapEnabled: false })
    if (path.endsWith('/members/batch')) return response({ items: [], total: 0 })
    if (path.includes('/member-candidates')) return response({ items: path.endsWith('?search=new') ? [
      { userId: 'a', name: '新人甲', email: 'new-a@example.test' },
      { userId: 'b', name: '新人乙', email: 'new-b@example.test' },
    ] : [] })
    if (path.endsWith('/members')) {
      return response({ items: members, total: members.length })
    }
    return response({ projectId: 'p', name: '协作项目', role, permissions: permissions[role] })
  })
  harness(<ProjectMembersModal projectId="p" onClose={() => {}} />)
  await screen.findByText('同事')
  await userEvent.click(screen.getByRole('combobox', { name: '新成员角色' }))
  await userEvent.click(await screen.findByText('仅进入 Bug 列表，支持评论、转派与状态流转，不可访问其他模块'))
  expect(screen.getByText('owner@example.test')).toBeInTheDocument()
  const picker = screen.getByRole('combobox', { name: '搜索成员' })
  await userEvent.click(picker)
  await userEvent.type(picker, 'new')
  await userEvent.click(await screen.findByText('new-a@example.test'))
  await userEvent.click(await screen.findByText('新人乙'))
  await userEvent.click(screen.getByRole('button', { name: '添加成员 (2)' }))
  await waitFor(() => expect(requests).toContainEqual({ path: '/v1/projects/p/members/batch', method: 'POST', body: { userIds: ['a', 'b'], role: 'developer' } }))
  await waitFor(() => expect(screen.getByRole('button', { name: '添加成员' })).toBeDisabled())
  await userEvent.click(screen.getByRole('button', { name: '同事的更多操作' }))
  await userEvent.click(await screen.findByText('转移项目所有权'))
  await userEvent.click(await screen.findByRole('button', { name: '确认转移' }))
  await waitFor(() => expect(screen.queryByRole('combobox', { name: '搜索成员' })).not.toBeInTheDocument())
  expect(await screen.findByRole('button', { name: '退出项目' })).toBeInTheDocument()
})
it('权限撤销后隐藏已缓存的项目内容', async () => {
  let denied = false
  vi.spyOn(globalThis, 'fetch').mockImplementation(async () => denied ? response({}, 403) : response({ name: '项目', role: 'viewer', permissions: ['read'] }))
  const client = harness(<ProjectAccessScope projectId="p"><div>已保存报告</div></ProjectAccessScope>)
  await screen.findByText('已保存报告')
  denied = true
  await client.invalidateQueries({ queryKey: ['projectAccess', 'p'] })
  await screen.findByText('无法访问此项目')
  expect(screen.queryByText('已保存报告')).toBeNull()
})

it('无权限按钮置灰，点击不打开确认框，只在悬停时说明原因', async () => {
  vi.spyOn(globalThis, 'fetch').mockImplementation(async () => response({ projectId: 'p', role: 'member', permissions: permissions.member }))
  const click = vi.fn()
  const parentClick = vi.fn()
  harness(<div onClick={parentClick}><Popconfirm title="不能打开的确认框"><ProjectActionButton projectId="p" action="manage" onClick={click}>禅道绑定</ProjectActionButton></Popconfirm></div>)
  const button = screen.getByRole('button', { name: '禅道绑定' })
  await waitFor(() => expect(button).toBeDisabled())
  fireEvent.click(button)
  fireEvent.click(button.parentElement!)
  expect(click).not.toHaveBeenCalled()
  expect(parentClick).not.toHaveBeenCalled()
  expect(screen.queryByText('不能打开的确认框')).not.toBeInTheDocument()
  await userEvent.hover(button.parentElement!)
  expect(await screen.findByRole('tooltip')).toHaveTextContent('仅项目所有者可以操作')
})

it('退出其他项目后保留当前项目和已加载的数据', async () => {
  useWorkbenchStore.setState({ activeProjectId: 'current' })
  const close = vi.fn()
  vi.spyOn(globalThis, 'fetch').mockImplementation(async input => String(input).endsWith('/members')
    ? response({ items: [], total: 0 })
    : response({ projectId: 'p', role: 'member', permissions: permissions.member }))
  const client = harness(<ProjectMembersModal projectId="p" onClose={close} />)
  client.setQueryData(['requirementsPool', 'current'], { total: 3 })
  await userEvent.click(await screen.findByRole('button', { name: '退出项目' }))
  await userEvent.click(await screen.findByRole('button', { name: /OK|确\s*定/ }))
  await waitFor(() => expect(close).toHaveBeenCalled())
  expect(useWorkbenchStore.getState().activeProjectId).toBe('current')
  expect(client.getQueryData(['requirementsPool', 'current'])).toEqual({ total: 3 })
})

it('普通成员不能搜索或添加成员', async () => {
  const fetch = vi.spyOn(globalThis, 'fetch').mockImplementation(async input => String(input).endsWith('/members')
    ? response({ items: [] }) : response({ projectId: 'p', role: 'member', permissions: permissions.member }))
  harness(<ProjectMembersModal projectId="p" onClose={() => {}} />)
  await screen.findByRole('button', { name: '退出项目' })
  expect(screen.queryByRole('combobox', { name: '搜索成员' })).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: '添加成员' })).not.toBeInTheDocument()
  expect(fetch.mock.calls.some(([url]) => String(url).includes('/member-candidates'))).toBe(false)
})

it('支持左侧按角色筛选、展示权限范围并通过顶栏图标筛选已有成员', async () => {
  vi.spyOn(globalThis, 'fetch').mockImplementation(async input => {
    const path = String(input)
    if (path.endsWith('/auth/config')) return response({ ldapEnabled: false })
    if (path.includes('/member-candidates')) return response({ items: [] })
    if (path.endsWith('/members')) {
      return response({
        items: [
          { userId: 'u1', name: 'limingjiang', email: 'limingjiang@zkirobo.com', role: 'owner' },
          { userId: 'u2', name: 'sunwei', email: 'sunwei@zkirobo.com', role: 'developer' },
        ],
      })
    }
    return response({ projectId: 'p', name: 'Zata-Platform', role: 'owner', permissions: permissions.owner })
  })
  harness(<ProjectMembersModal projectId="p" onClose={() => {}} />)
  await screen.findByText('limingjiang')
  expect(screen.getByText('sunwei')).toBeInTheDocument()

  await userEvent.click(screen.getByRole('button', { name: /开发（仅 Bug）/ }))
  expect(screen.getByText('开发权限范围')).toBeInTheDocument()
  expect(screen.getByText('sunwei')).toBeInTheDocument()
  expect(screen.queryByText('limingjiang')).not.toBeInTheDocument()

  await userEvent.click(screen.getByRole('button', { name: /全部成员/ }))
  await userEvent.click(screen.getByRole('button', { name: '筛选已有成员' }))
  await userEvent.type(screen.getByRole('textbox', { name: '筛选已有成员' }), 'liming')
  expect(screen.getByText('limingjiang')).toBeInTheDocument()
  expect(screen.queryByText('sunwei')).not.toBeInTheDocument()
})

it.each([
  [true, '未找到已登录平台的活跃用户；若为 AD/LDAP 账号，请先让对方登录一次平台'],
  [false, '未找到匹配的活跃用户，请确认对方已注册账号'],
] as const)('根据 LDAP 配置 %s 提示空结果并标记已加入成员', async (ldapEnabled, guidance) => {
  vi.spyOn(globalThis, 'fetch').mockImplementation(async input => {
    const path = String(input)
    if (path.endsWith('/auth/config')) return response({ ldapEnabled })
    if (path.includes('/member-candidates')) return response({ items: [] })
    if (path.endsWith('/members')) return response({ items: [{ userId: 'o', name: '自己', email: 'Owner@example.test', role: 'owner' }] })
    return response({ projectId: 'p', role: 'owner', permissions: permissions.owner })
  })
  harness(<ProjectMembersModal projectId="p" onClose={() => {}} />)
  await screen.findByText('自己')
  const picker = screen.getByRole('combobox', { name: '搜索成员' })
  await waitFor(() => expect(picker).toBeEnabled())
  await userEvent.click(picker)
  expect(picker).toHaveAttribute('aria-expanded', 'true')
  expect(await screen.findByText(guidance)).toBeInTheDocument()
  await userEvent.type(picker, 'OWNER')
  expect((await screen.findByText('已在项目中')).closest('[role="option"]')).toHaveAttribute('aria-disabled', 'true')
})

it('跨搜索保留已选成员的用户名，并按选择顺序提交用户 ID', async () => {
  const batches: unknown[] = []
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const path = String(input)
    if (path.endsWith('/auth/config')) return response({ ldapEnabled: false })
    if (path.endsWith('/members/batch')) {
      batches.push(JSON.parse(String(init?.body)))
      return response({ items: [] })
    }
    if (path.endsWith('/member-candidates?search=alice')) return response({ items: [{ userId: 'uid-101', name: 'Alice' }] })
    if (path.endsWith('/member-candidates?search=bob')) return response({ items: [{ userId: 'uid-202', name: 'Bob' }] })
    if (path.endsWith('/members') || path.includes('/member-candidates')) return response({ items: [] })
    return response({ projectId: 'p', role: 'owner', permissions: permissions.owner })
  })
  harness(<ProjectMembersModal projectId="p" onClose={() => {}} />)
  const picker = await screen.findByRole('combobox', { name: '搜索成员' })
  await waitFor(() => expect(picker).toBeEnabled())
  await userEvent.type(picker, 'alice')
  await userEvent.click(await screen.findByText('Alice'))
  await userEvent.clear(picker)
  await userEvent.type(picker, 'bob')
  const chip = { selector: '.ant-select-selection-item-content' }
  expect(screen.getByText('Alice', chip)).toBeInTheDocument()
  const bob = await screen.findByText('Bob')
  expect(screen.getByText('Alice', chip)).toBeInTheDocument()
  expect(screen.queryByText('uid-101')).toBeNull()
  await userEvent.click(bob)
  await userEvent.click(screen.getByRole('button', { name: '添加成员 (2)' }))
  await waitFor(() => expect(batches).toEqual([{ userIds: ['uid-101', 'uid-202'], role: 'member' }]))
})
