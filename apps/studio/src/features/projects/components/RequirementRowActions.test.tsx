import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import { TestThemeProvider } from '@/test/TestThemeProvider'
import { seedOwnerProject } from '@/test/projectAccess'
import { RequirementRowActions } from './RequirementRowActions'

const clients: QueryClient[] = []
afterEach(() => { cleanup(); clients.splice(0).forEach(client => client.clear()) })
function mount(write = true, member = false) {
  const client = new QueryClient(); clients.push(client); seedOwnerProject(client)
  if (!write) client.setQueryData(['projectAccess', 'project-1'], { projectId: 'project-1', role: 'viewer', permissions: ['read'] })
  else if (member) client.setQueryData(['projectAccess', 'project-1'], { projectId: 'project-1', role: 'member', permissions: ['read', 'write'] })
  const callbacks = { onEdit: vi.fn(), onCodeBind: vi.fn(), onDelete: vi.fn().mockResolvedValue(undefined) }
  render(<TestThemeProvider><QueryClientProvider client={client}><RequirementRowActions name="示例需求" canWrite={write} deleting={false} {...callbacks} /></QueryClientProvider></TestThemeProvider>)
  return callbacks
}
it('删除需二次确认，取消不提交', async () => {
  const callbacks = mount()
  const user = userEvent.setup()
  await user.click(screen.getByRole('button', { name: '删除需求' }))
  const dialog = await screen.findByRole('dialog')
  expect(dialog).toHaveTextContent('示例需求')
  expect(callbacks.onDelete).not.toHaveBeenCalled()
  await user.click(within(dialog).getByRole('button', { name: /取\s*消/ }))
  expect(callbacks.onDelete).not.toHaveBeenCalled()
  await user.click(screen.getByRole('button', { name: '删除需求' }))
  await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: /删\s*除/ }))
  expect(callbacks.onDelete).toHaveBeenCalledOnce()
})
it('普通成员可以直接关联软件仓库，不再收进更多菜单', async () => {
  const callbacks = mount(true, true)
  const user = userEvent.setup()
  expect(screen.queryByRole('button', { name: /更多/ })).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: '关联软件仓库' }))
  expect(callbacks.onCodeBind).toHaveBeenCalledOnce()
})
it('只读成员不可编辑、关联或删除', () => {
  mount(false)
  expect(screen.queryByRole('button', { name: /更多/ })).not.toBeInTheDocument()
  expect(screen.getByRole('button', { name: '编辑需求' })).toBeDisabled()
  expect(screen.getByRole('button', { name: '关联软件仓库' })).toBeDisabled()
  expect(screen.getByRole('button', { name: '删除需求' })).toBeDisabled()
})
