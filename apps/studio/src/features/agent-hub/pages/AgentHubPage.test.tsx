import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, expect, it, vi } from 'vitest'
import { agentApi } from '../api/agent.api'
import { AgentHubPage } from './AgentHubPage'

vi.mock('@/shared/utils/feedback', () => ({ message: { success: vi.fn(), error: vi.fn() } }))

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

it('requires explicit independent generation permissions and current project execute access', async () => {
  vi.spyOn(agentApi, 'grants').mockResolvedValue({
    enabled: true, items: [], hasMore: false, supportedOperations: ['generation:read', 'generation:run', 'generation:cancel', 'generation:external', 'generation:self-check'],
  })
  render(<QueryClientProvider client={new QueryClient()}><MemoryRouter>
    <AgentHubPage userName="tester" projects={[
      { name: '可执行', projectId: 'P', permissions: ['read', 'execute'] },
      { name: '仅查看', projectId: 'Q', permissions: ['read'] },
    ]} />
  </MemoryRouter></QueryClientProvider>)
  fireEvent.click(screen.getByRole('tab', { name: '签发 PAT' }))
  expect(await screen.findByText('发起平台生成会消耗项目模型额度')).toBeVisible()
  expect(screen.getByText('外部生成会将已采用的业务材料交给本地 Agent')).toBeVisible()
  const allowed = within(screen.getByRole('group', { name: '可执行' }))
  const viewer = within(screen.getByRole('group', { name: '仅查看' }))
  for (const name of ['发起平台生成', '取消本授权发起的生成', '外部生成功能链候选', '记录功能候选自检与答复']) {
    expect(allowed.getByRole('checkbox', { name })).not.toBeChecked()
    expect(viewer.getByRole('checkbox', { name })).toBeDisabled()
  }
  fireEvent.click(allowed.getByRole('checkbox', { name: '发起平台生成' }))
  expect(allowed.getByRole('checkbox', { name: '发起平台生成' })).toBeChecked()
  expect(allowed.getByRole('checkbox', { name: '取消本授权发起的生成' })).not.toBeChecked()
})

it('renders grants as Studio entity cards and opens the permission detail drawer', async () => {
  vi.spyOn(agentApi, 'grants').mockResolvedValue({
    enabled: true,
    hasMore: false,
    items: [{
      grantId: 'grant-1234',
      name: 'MTX CLI / dhm-night',
      kind: 'device',
      active: true,
      expiresAt: '2026-12-16T23:00:00Z',
      revokedAt: null,
      lastUsedAt: '2026-12-16T01:00:00Z',
      pairs: [
        { projectId: 'P', operation: 'requirement:read', effective: true },
        { projectId: 'P', operation: 'generation:external', effective: true },
      ],
    }],
  })
  render(<QueryClientProvider client={new QueryClient()}><MemoryRouter>
    <AgentHubPage userName="tester" projects={[{ name: 'Zaka-Platform', projectId: 'P', permissions: ['read', 'execute'] }]} />
  </MemoryRouter></QueryClientProvider>)
  expect(await screen.findByText('MTX CLI / dhm-night')).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: '权限明细' }))
  expect(await screen.findByText('已授予的项目权限（共 2 项）')).toBeVisible()
  expect(screen.getByText('外部生成功能链候选')).toBeVisible()
})

it('defaults to device approval on /agent-hub/authorize', async () => {
  vi.spyOn(agentApi, 'grants').mockResolvedValue({ enabled: true, items: [], hasMore: false })
  render(<QueryClientProvider client={new QueryClient()}><MemoryRouter initialEntries={['/agent-hub/authorize']}>
    <AgentHubPage userName="tester" projects={[]} />
  </MemoryRouter></QueryClientProvider>)
  expect(await screen.findByRole('textbox', { name: '设备码' })).toBeVisible()
  expect(screen.getByRole('tab', { name: '设备码审批' })).toHaveAttribute('aria-selected', 'true')
})

it('customizes a natural-language example without dispatching a task', async () => {
  vi.spyOn(agentApi, 'grants').mockResolvedValue({ enabled: true, items: [], hasMore: false })
  const writeText = vi.fn().mockResolvedValue(undefined)
  const clipboard = Object.getOwnPropertyDescriptor(navigator, 'clipboard')
  Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true })
  try {
    render(<QueryClientProvider client={new QueryClient()}><MemoryRouter initialEntries={['/agent-hub']}>
      <AgentHubPage userName="tester" projects={[]} />
    </MemoryRouter></QueryClientProvider>)
    fireEvent.click(screen.getByRole('tab', { name: '如何使用 MTX' }))
    fireEvent.change(screen.getByLabelText('项目名称或编号'), { target: { value: '  示例项目 ' } })
    fireEvent.change(screen.getByLabelText('需求名称或编号'), { target: { value: '保存订单' } })
    fireEvent.click(screen.getByRole('button', { name: '复制生成测试点示例' }))
    await vi.waitFor(() => expect(writeText).toHaveBeenCalledTimes(1))
    expect(writeText.mock.calls[0][0]).toContain('「示例项目」项目下的「保存订单」需求')
    expect(writeText.mock.calls[0][0]).not.toMatch(/mtx|skill/i)
    fireEvent.click(screen.getByRole('button', { name: '查看本人授权' }))
    expect(screen.getByRole('tab', { name: /本人授权/ })).toHaveAttribute('aria-selected', 'true')
  } finally {
    if (clipboard) Object.defineProperty(navigator, 'clipboard', clipboard)
    else Reflect.deleteProperty(navigator, 'clipboard')
  }
})

it('opens the usage deep link and shows CLI creation permissions and web shortcuts', async () => {
  vi.spyOn(agentApi, 'grants').mockResolvedValue({ enabled: true, items: [], hasMore: false })
  render(<QueryClientProvider client={new QueryClient()}><MemoryRouter initialEntries={['/agent-hub/usage']}>
    <AgentHubPage userName="tester" projects={[]} />
  </MemoryRouter></QueryClientProvider>)
  expect(screen.getByRole('tab', { name: '如何使用 MTX' })).toHaveAttribute('aria-selected', 'true')
  fireEvent.click(screen.getByText('能创建迭代和需求吗？'))
  expect(await screen.findByText(/CLI 和服务端均支持 0.8.0 创建能力时/)).toBeInTheDocument()
  expect(screen.getByRole('link', { name: '迭代与需求' })).toHaveAttribute('href', '/projects')
})

it('keeps creation outside presets and requires write rather than execute', async () => {
  vi.spyOn(agentApi, 'grants').mockResolvedValue({
    enabled: true, items: [], hasMore: false, supportedOperations: ['sprint:create', 'requirement:create', 'project:read'],
  })
  render(<QueryClientProvider client={new QueryClient()}><MemoryRouter>
    <AgentHubPage userName="tester" projects={[
      { name: '编辑者', projectId: 'P', permissions: ['project_read', 'write'] },
      { name: '执行者', projectId: 'Q', permissions: ['project_read', 'execute'] },
    ]} />
  </MemoryRouter></QueryClientProvider>)
  fireEvent.click(screen.getByRole('tab', { name: '签发 PAT' }))
  await screen.findByText('创建权限会写入正式项目')
  const editor = within(screen.getByRole('group', { name: '编辑者' }))
  const runner = within(screen.getByRole('group', { name: '执行者' }))
  for (const name of ['创建迭代', '创建需求']) {
    expect(editor.getByRole('checkbox', { name })).not.toBeChecked()
    expect(runner.getByRole('checkbox', { name })).toBeDisabled()
  }
  const sprint = editor.getByRole('checkbox', { name: '创建迭代' })
  fireEvent.click(sprint)
  expect(sprint).toBeChecked()
  expect(editor.getByRole('checkbox', { name: '创建需求' })).not.toBeChecked()
  fireEvent.click(editor.getByRole('button', { name: '只读助手' }))
  expect(sprint).not.toBeChecked()
})

it('核对期间锁定短码，按核对过的请求审批，切换到 PAT 后清空设备权限', async () => {
  vi.spyOn(agentApi, 'grants').mockResolvedValue({ enabled: true, items: [], hasMore: false, supportedOperations: ['case:read'] })
  type Device = Awaited<ReturnType<typeof agentApi.inspect>>
  let resolveDevice!: (device: Device) => void
  const pending = new Promise<Device>(resolve => { resolveDevice = resolve })
  const inspect = vi.spyOn(agentApi, 'inspect').mockReturnValue(pending)
  const decide = vi.spyOn(agentApi, 'decide').mockResolvedValue({})
  render(<QueryClientProvider client={new QueryClient()}><MemoryRouter initialEntries={['/agent-hub/authorize']}>
    <AgentHubPage userName="tester" projects={[{ name: '示例', projectId: 'P', permissions: ['read'] }]} />
  </MemoryRouter></QueryClientProvider>)
  const input = screen.getByRole('textbox', { name: '设备码' })
  fireEvent.change(input, { target: { value: ' ABCD ' } })
  const button = screen.getByRole('button', { name: '核对设备' })
  await vi.waitFor(() => expect(button).toBeEnabled())
  fireEvent.click(button)
  expect(input).toBeDisabled()
  expect(inspect).toHaveBeenCalledWith('ABCD')
  resolveDevice({ clientName: 'CLI', operations: ['case:read'], requestId: 'A', expiresAt: '2026-12-17T10:00:00Z' })
  expect(await screen.findByText(/设备码 ABCD ·/)).toBeVisible()
  fireEvent.click(screen.getByRole('checkbox', { name: '功能用例' }))
  fireEvent.click(screen.getByRole('button', { name: '批准授权' }))
  expect(decide).toHaveBeenCalledWith('A', [{ projectId: 'P', operation: 'case:read' }])
  await vi.waitFor(() => expect(screen.getByRole('tab', { name: '签发 PAT' })).toBeEnabled())
  fireEvent.click(screen.getByRole('tab', { name: '签发 PAT' }))
  expect(await screen.findByRole('checkbox', { name: '功能用例' })).not.toBeChecked()
})
