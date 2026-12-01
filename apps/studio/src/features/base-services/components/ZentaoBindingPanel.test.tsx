import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { api } from '@/services/api'
import { sharedServicesApi, type SharedService } from '../api/sharedServices.api'
import { zentaoMcpApi } from '../api/zentaoMcp.api'
import { ZentaoBindingModal } from './ZentaoBindingPanel'

const permissions = vi.hoisted(() => ({ manage: true }))
vi.mock('@/domain/projects/hooks/useProjectAccess', () => ({ useProjectAccess: () => ({ can: () => permissions.manage }) }))
vi.mock('@/shared/utils/feedback', () => ({ message: { success: vi.fn(), error: vi.fn() } }))
const clients: QueryClient[] = []
function list<T>(items: T[]) { return Object.assign([...items], { items: [...items], total: items.length }) }
const service: SharedService = { serviceId: 'mcp1', projectId: 'p1', provider: 'mcp', name: '禅道 MCP', baseUrl: 'http://mcp.test/mcp', modelId: '', templateId: 'zentao', zentaoInstanceUrl: 'http://zentao.test', authorization: { status: 'authorized', connectionId: 'own-mcp' } }
const projectBinding = { bindingId: 'b1', provider: 'zentao', status: 'active', instanceUrl: 'http://zentao.test', remoteResourceId: '101', remoteNameSnapshot: '项目101' }
function mount() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  clients.push(client)
  render(<QueryClientProvider client={client}><ZentaoBindingModal open onClose={vi.fn()} projectId="p1" /></QueryClientProvider>)
  return client
}
beforeEach(() => {
  permissions.manage = true
  vi.spyOn(sharedServicesApi, 'list').mockResolvedValue(list([service]))
  vi.spyOn(api, 'getProjectBindings').mockResolvedValue(list([]))
  vi.spyOn(zentaoMcpApi, 'resources').mockImplementation(async (_pid, kind) => list(kind === 'projects' ? [{ id: '101', name: '项目101' }] : []))
})
afterEach(() => { cleanup(); clients.forEach(c => c.clear()); clients.length = 0; vi.restoreAllMocks() })

it('creates a project binding through the project MCP without selecting an old connection', async () => {
  const create = vi.spyOn(api, 'createProjectBinding').mockResolvedValue(projectBinding)
  mount()
  const select = await screen.findByRole('combobox', { name: '禅道项目' })
  await userEvent.click(select)
  await userEvent.click(await screen.findByText('项目101 (101)'))
  await userEvent.click(screen.getByRole('button', { name: '绑 定' }))
  await waitFor(() => expect(create).toHaveBeenCalledWith('p1', { provider: 'zentao', remoteResourceId: '101', mcpServiceId: 'mcp1' }))
})

it('updates an existing project binding and invalidates dependent lists', async () => {
  vi.mocked(api.getProjectBindings).mockResolvedValue(list([projectBinding]))
  const update = vi.spyOn(api, 'updateProjectBinding').mockResolvedValue(projectBinding)
  const client = mount()
  const keys = [['projectBindings', 'p1'], ['sprints', 'p1'], ['requirementsPool', 'p1'], ['bugZentaoPush']]
  keys.forEach(key => client.setQueryData(key, []))
  const invalidate = vi.spyOn(client, 'invalidateQueries')
  await screen.findByRole('combobox', { name: '禅道项目' })
  await userEvent.click(screen.getByRole('button', { name: '重新绑定' }))
  await waitFor(() => expect(update).toHaveBeenCalledWith('p1', 'b1', { remoteResourceId: '101', mcpServiceId: 'mcp1', confirmInstanceSwitch: false }))
  await waitFor(() => keys.forEach(key => expect(invalidate).toHaveBeenCalledWith({ queryKey: [key[0]] })))
})

it('unbinds the project binding and invalidates dependent lists', async () => {
  vi.mocked(api.getProjectBindings).mockResolvedValue(list([projectBinding]))
  const remove = vi.spyOn(api, 'deleteProjectBinding').mockResolvedValue({})
  const client = mount()
  const keys = [['projectBindings', 'p1'], ['sprints', 'p1'], ['requirementsPool', 'p1']]
  keys.forEach(key => client.setQueryData(key, []))
  const invalidate = vi.spyOn(client, 'invalidateQueries')
  await userEvent.click(await screen.findByRole('button', { name: /解\s*绑/ }))
  await userEvent.click(await screen.findByRole('button', { name: /OK|确\s*定/ }))
  await waitFor(() => expect(remove).toHaveBeenCalledWith('p1', 'b1'))
  await waitFor(() => keys.forEach(key => expect(invalidate).toHaveBeenCalledWith({ queryKey: [key[0]] })))
})

it('directs an unauthorized member to MCP configuration and does not query candidates', async () => {
  vi.mocked(sharedServicesApi.list).mockResolvedValue(list([{ ...service, authorization: { status: 'unauthorized' as const } }]))
  mount()
  expect(await screen.findByText('请在基础服务 → MCP 中配置本人的 Token')).toBeInTheDocument()
  expect(screen.getByRole('link', { name: '前往配置' })).toHaveAttribute('href', '/base-services?tab=mcp')
  expect(zentaoMcpApi.resources).not.toHaveBeenCalled()
})

it('requires confirmation when the project selection changes the actual instance', async () => {
  vi.mocked(api.getProjectBindings).mockResolvedValue(list([{ ...projectBinding, instanceUrl: 'http://another.test' }]))
  const update = vi.spyOn(api, 'updateProjectBinding').mockResolvedValue(projectBinding)
  mount()
  const checkbox = await screen.findByRole('checkbox')
  await screen.findByRole('combobox', { name: '禅道项目' })
  expect(screen.getByRole('button', { name: '重新绑定' })).toBeDisabled()
  await userEvent.click(checkbox)
  await userEvent.click(screen.getByRole('button', { name: '重新绑定' }))
  await waitFor(() => expect(update).toHaveBeenCalledWith('p1', 'b1', { remoteResourceId: '101', mcpServiceId: 'mcp1', confirmInstanceSwitch: true }))
})

it('selects a project MCP and fetches candidates using its service ID', async () => {
  vi.mocked(sharedServicesApi.list).mockResolvedValue(list([service, { ...service, serviceId: 'mcp2', name: '另一项 MCP' }]))
  const create = vi.spyOn(api, 'createProjectBinding').mockResolvedValue(projectBinding)
  mount()
  const select = await screen.findByRole('combobox', { name: '项目 MCP 服务' })
  expect(zentaoMcpApi.resources).not.toHaveBeenCalled()
  await userEvent.click(select)
  await userEvent.click(await screen.findByText('另一项 MCP · http://zentao.test'))
  await userEvent.click(await screen.findByRole('combobox', { name: '禅道项目' }))
  await userEvent.click(await screen.findByText('项目101 (101)'))
  await userEvent.click(screen.getByRole('button', { name: '绑 定' }))
  await waitFor(() => expect(create).toHaveBeenCalledWith('p1', { provider: 'zentao', remoteResourceId: '101', mcpServiceId: 'mcp2' }))
  expect(zentaoMcpApi.resources).toHaveBeenCalledWith('p1', 'projects', undefined, 'mcp2')
})

it('does not replace a deleted selected MCP with another authorized service', async () => {
  vi.mocked(api.getProjectBindings).mockResolvedValue(list([{ ...projectBinding, mcpServiceId: 'deleted' }]))
  mount()
  await screen.findByText('项目绑定所选 MCP 已不存在，请重新选择')
  expect(zentaoMcpApi.resources).not.toHaveBeenCalled()
})
