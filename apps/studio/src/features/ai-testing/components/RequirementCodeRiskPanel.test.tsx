import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, expect, it, vi } from 'vitest'
import { seedOwnerProject } from '@/test/projectAccess'
import { TestThemeProvider } from '@/test/TestThemeProvider'
import { aiTestingApi } from '../api/aiTesting.api'
import { useRequirementCodeRiskWorkspace } from '../hooks/useRequirementCodeRiskWorkspace'
import { RequirementCodeRiskPanel } from './RequirementCodeRiskPanel'

const instanceUrl = 'https://git.test'
const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity, retry: false } } })
afterEach(() => {
  cleanup()
  client.clear()
  vi.restoreAllMocks()
})

function Panel() {
  const workspace = useRequirementCodeRiskWorkspace('req', 'project-1', true)
  return <RequirementCodeRiskPanel workspace={workspace} canWrite />
}

async function openPanel(count = 1, adopted = true) {
  seedOwnerProject(client)
  vi.spyOn(client, 'invalidateQueries').mockResolvedValue(undefined)
  client.setQueryData(['codeRiskTasks', 'project-1', 'req'], [{ taskId: 'task' }])
  client.setQueryData(['codeRiskTaskRuns', 'task', 1, 100], [])
  client.setQueryData(['requirementSoftwareRepositories', 'req'], [
    { branch: 'dev', baselineBranch: 'main', repository: { instanceUrl } },
  ])
  client.setQueryData(['candidateWorkflow', 'req', 'requirement_analysis', 'extracting_text', 'current'],
    { candidateId: adopted ? 'material' : null })
  const connections = Array.from({ length: count }, (_, index) => ({
    connectionId: String(index), name: '连接' + index, status: 'active', baseUrl: instanceUrl,
  }))
  client.setQueryData(['llmConnections', 'project-1', 'select'], connections)
  client.setQueryData(['gitlabConnections', 'project-1', 'select'], connections)
  const launch = vi.spyOn(aiTestingApi, 'runCodeRiskTask').mockResolvedValue({ runId: 'run' } as never)
  const user = userEvent.setup()
  render(<QueryClientProvider client={client}><MemoryRouter><TestThemeProvider>
    <Panel />
  </TestThemeProvider></MemoryRouter></QueryClientProvider>)
  await user.click(screen.getByRole('button', { name: '发起分析' }))
  expect(screen.getByRole('dialog')).toHaveStyle({ width: '520px' })
  expect(launch).not.toHaveBeenCalled()
  return { user, launch, confirm: screen.getByRole('button', { name: '开始分析' }) }
}

it('单模型自动预选，隐藏单个实例授权并透传生成要求', async () => {
  const { user, launch, confirm } = await openPanel()
  expect(screen.getByRole('combobox', { name: '本次使用的模型' })).toBeInTheDocument()
  expect(screen.getByText('连接0')).toBeInTheDocument()
  expect(screen.queryByText(/GitLab/)).toBeNull()
  await user.type(screen.getByLabelText('生成要求（选填）'), '检查权限')
  await user.click(confirm)
  await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  expect(launch).toHaveBeenCalledWith('task', expect.objectContaining({
    llmConnectionId: '0', gitlabConnectionIds: { [instanceUrl]: '0' }, instruction: '检查权限',
  }))
})

it('多个模型与授权在同一弹窗内选择后才能提交', async () => {
  const { user, confirm, launch } = await openPanel(2)
  expect(confirm).toBeDisabled()
  await user.click(screen.getByRole('combobox', { name: '本次使用的模型' }))
  await user.click(await screen.findByText('连接1'))
  expect(confirm).toBeDisabled()
  await user.click(screen.getByRole('combobox', { name: 'GitLab 授权 · ' + instanceUrl }))
  await user.click(await screen.findByText('连接0 · ' + instanceUrl))
  expect(screen.getAllByRole('dialog')).toHaveLength(1)
  await user.click(confirm)
  await waitFor(() => expect(launch).toHaveBeenCalledWith('task', expect.objectContaining({
    llmConnectionId: '1', gitlabConnectionIds: { [instanceUrl]: '0' }, instruction: undefined,
  })))
})

it('缺少模型和实例授权时分别提示配置', async () => {
  const { confirm } = await openPanel(0)
  expect(screen.getAllByText('去基础服务配置')).toHaveLength(2)
  expect(confirm).toBeDisabled()
})

it('材料未采用时说明禁用原因', async () => {
  const { confirm } = await openPanel(1, false)
  expect(screen.getByText('请先采用有效的材料整理结果')).toBeInTheDocument()
  expect(confirm).toBeDisabled()
})
