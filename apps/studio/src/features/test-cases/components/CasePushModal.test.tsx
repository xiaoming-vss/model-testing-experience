import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { api } from '@/services/api'
import { notify } from '@/shared/utils/toast'
import { zentaoMcpApi } from '@/features/base-services/api/zentaoMcp.api'
import { functionTestingApi } from '../api/functionTesting.api'
import { CasePushModal } from './CasePushModal'

const access = vi.hoisted(() => ({ role: 'owner' }))
vi.mock('@/domain/projects/hooks/useProjectAccess', () => ({ useProjectAccess: () => ({ project: { role: access.role }, can: () => true }) }))
vi.mock('@/shared/utils/toast', () => ({
  notify: { success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn() },
}))
const row = { caseId: 'case', title: '登录成功', candidates: [{ id: 41, title: '登录成功' }], mappedRemoteCaseId: null, operation: null }
const list = <T,>(items: T[]) => Object.assign([...items], { items: [...items], total: items.length })
function mount(caseIds = ['case']) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  render(<QueryClientProvider client={client}><CasePushModal projectId="project" suiteId="suite" caseIds={caseIds} count={caseIds.length} onClose={vi.fn()} /></QueryClientProvider>)
  return client
}
async function selectTarget() {
  await userEvent.click(await screen.findByRole('combobox', { name: '禅道执行' }))
  await userEvent.click(await screen.findByText('迭代一 (20)', { selector: '.ant-select-item-option-content' }))
  await userEvent.click(await screen.findByRole('combobox', { name: '禅道需求' }))
  await userEvent.click(await screen.findByText('需求一 (30)', { selector: '.ant-select-item-option-content' }))
}
beforeEach(() => {
  access.role = 'owner'
  vi.spyOn(api, 'getProjectBindings').mockResolvedValue(list([{ provider: 'zentao', bindingId: 'b1', status: 'active', remoteResourceId: '10', mcpServiceId: 'mcp1' }]) as never)
  vi.spyOn(zentaoMcpApi, 'resources').mockImplementation(async (_projectId, kind) => list(kind === 'executions'
    ? [{ id: '20', name: '迭代一' }]
    : [{ id: '30', name: '需求一' }]) as never)
})
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.clearAllMocks() })

it('同名用例没有默认覆盖选项，显式选择后才可提交', async () => {
  vi.spyOn(functionTestingApi, 'previewFunctionCasePush').mockResolvedValue({ canConfirmNotApplied: access.role === 'owner', items: [row] })
  const push = vi.spyOn(functionTestingApi, 'importFunctionTestCasesToZentao').mockResolvedValue({ status: 'success', importedCaseCount: 1, items: [{ caseId: 'case', status: 'success', remoteCaseId: 41 }] })
  mount()
  expect(screen.getByTitle('测试集「当前测试集」')).toHaveTextContent('测试集「当前测试集」')
  await selectTarget()
  await userEvent.click(screen.getByRole('button', { name: '预览并核对' }))
  await screen.findByText('登录成功')
  expect(screen.getByRole('button', { name: '确认推送' })).toBeDisabled()
  await userEvent.click(screen.getByLabelText('推送方式：登录成功'))
  await userEvent.click(await screen.findByText('绑定 #41 · 登录成功'))
  await userEvent.click(screen.getByRole('button', { name: '确认推送' }))
  await waitFor(() => expect(push).toHaveBeenCalledWith('suite', expect.objectContaining({ executionId: 20, storyId: 30, choices: { case: 41 }, requestId: expect.any(String) })))
})

it('预览失败使用全局轻提示，不在弹窗内堆叠错误条', async () => {
  vi.spyOn(functionTestingApi, 'previewFunctionCasePush').mockRejectedValue(new Error('资源不存在'))
  mount()
  await selectTarget()
  await userEvent.click(screen.getByRole('button', { name: '预览并核对' }))
  await waitFor(() => expect(notify.error).toHaveBeenCalledWith({ title: '操作未完成', description: '资源不存在' }))
  expect(screen.queryByText('操作未完成')).not.toBeInTheDocument()
})

it('批量改为新建时保留已有稳定映射', async () => {
  vi.spyOn(functionTestingApi, 'previewFunctionCasePush').mockResolvedValue({ items: [
    row,
    { ...row, caseId: 'mapped', title: '稳定映射', mappedRemoteCaseId: 42, candidates: [] },
  ] })
  const push = vi.spyOn(functionTestingApi, 'importFunctionTestCasesToZentao').mockResolvedValue({ status: 'success', importedCaseCount: 2 })
  mount(['case', 'mapped'])
  await selectTarget()
  await userEvent.click(screen.getByRole('button', { name: '预览并核对' }))
  await userEvent.click(await screen.findByLabelText('推送方式：登录成功'))
  await userEvent.click(await screen.findByText('绑定 #41 · 登录成功'))
  await userEvent.click(screen.getByRole('button', { name: '未绑定按新建' }))
  await userEvent.click(screen.getByRole('button', { name: '确认推送' }))
  await waitFor(() => expect(push).toHaveBeenCalledWith('suite', expect.objectContaining({ choices: { case: 0, mapped: 42 } })))
})

it('已绑定用例在禅道删除后按新建推送', async () => {
  vi.spyOn(functionTestingApi, 'previewFunctionCasePush').mockResolvedValue({ canConfirmNotApplied: access.role === 'owner', items: [{ ...row, candidates: [], mappedRemoteDeleted: true }] })
  const push = vi.spyOn(functionTestingApi, 'importFunctionTestCasesToZentao').mockResolvedValue({ status: 'success', importedCaseCount: 1, items: [{ caseId: 'case', status: 'success', action: 'create', remoteCaseId: 42 }] })
  mount()
  await selectTarget()
  await userEvent.click(screen.getByRole('button', { name: '预览并核对' }))
  await screen.findByText('原绑定用例已在禅道删除，请核对推送方式')
  await userEvent.click(screen.getByRole('button', { name: '确认推送' }))
  await waitFor(() => expect(push).toHaveBeenCalledWith('suite', expect.objectContaining({ choices: { case: 0 } })))
})

it('请求失败后重试复用原编号和内容', async () => {
  vi.spyOn(functionTestingApi, 'previewFunctionCasePush').mockResolvedValue({ canConfirmNotApplied: access.role === 'owner', items: [{ ...row, candidates: [] }] })
  const push = vi.spyOn(functionTestingApi, 'importFunctionTestCasesToZentao').mockRejectedValueOnce(new Error('连接中断')).mockResolvedValue({ status: 'success', importedCaseCount: 1 })
  mount()
  await selectTarget()
  await userEvent.click(screen.getByRole('button', { name: '预览并核对' }))
  await screen.findByText('登录成功')
  await userEvent.click(screen.getByRole('button', { name: '确认推送' }))
  await waitFor(() => expect(notify.error).toHaveBeenCalledWith({ title: '操作未完成', description: '连接中断。可用原请求重试查询结果，系统不会重复发放写许可。' }))
  expect(screen.queryByText('操作未完成')).not.toBeInTheDocument()
  await userEvent.click(await screen.findByRole('button', { name: '用原请求查询／重试' }))
  await waitFor(() => expect(push).toHaveBeenCalledTimes(2))
  expect(push.mock.calls[1][1]).toEqual(push.mock.calls[0][1])
})

it('推送未全部完成时可在结果页用原请求查询', async () => {
  vi.spyOn(functionTestingApi, 'previewFunctionCasePush').mockResolvedValue({ canConfirmNotApplied: access.role === 'owner', items: [{ ...row, candidates: [] }] })
  const push = vi.spyOn(functionTestingApi, 'importFunctionTestCasesToZentao').mockResolvedValue({ status: 'partial', importedCaseCount: 0, items: [{ caseId: 'case', status: 'failed', errorMessage: '连接中断' }] })
  mount()
  await selectTarget()
  await userEvent.click(screen.getByRole('button', { name: '预览并核对' }))
  await screen.findByText('登录成功')
  await userEvent.click(screen.getByRole('button', { name: '确认推送' }))
  const retry = await screen.findByRole('button', { name: '用原请求查询／重试' })
  expect(retry).toBeEnabled()
  await userEvent.click(retry)
  await waitFor(() => expect(push).toHaveBeenCalledTimes(2))
  expect(push.mock.calls[1][1]).toEqual(push.mock.calls[0][1])
})

it('重新打开时读取未决记录，阻止推送并提供核对入口', async () => {
  vi.spyOn(functionTestingApi, 'previewFunctionCasePush').mockResolvedValue({ canConfirmNotApplied: access.role === 'owner', items: [{ ...row, operation: { caseId: 'case', operationId: 'operation', status: 'uncertain' } }] })
  const reconcile = vi.spyOn(functionTestingApi, 'reconcileFunctionCasePush').mockResolvedValue({ status: 'success', remoteCaseId: 41 })
  mount()
  await selectTarget()
  await userEvent.click(screen.getByRole('button', { name: '预览并核对' }))
  await screen.findByText('存在未决写入，暂不能推送')
  expect(screen.getByRole('button', { name: '确认推送' })).toBeDisabled()
  await userEvent.click(screen.getByRole('button', { name: '核对结果' }))
  await userEvent.type(screen.getByLabelText('已找到的禅道用例 ID'), '41')
  await userEvent.click(screen.getByRole('button', { name: '确认已有结果' }))
  await waitFor(() => expect(reconcile).toHaveBeenCalledWith('suite', 'operation', { resolution: 'confirm', remoteCaseId: 41 }))
})

it('普通成员不能看到人工解除未写入的操作', async () => {
  access.role = 'member'
  vi.spyOn(functionTestingApi, 'previewFunctionCasePush').mockResolvedValue({ canConfirmNotApplied: access.role === 'owner', items: [{ ...row, operation: { caseId: 'case', operationId: 'operation', status: 'uncertain' } }] })
  mount()
  await selectTarget()
  await userEvent.click(screen.getByRole('button', { name: '预览并核对' }))
  await userEvent.click(await screen.findByRole('button', { name: '核对结果' }))
  expect(screen.queryByRole('button', { name: '确认未写入并解除锁定' })).not.toBeInTheDocument()
})

it('恢复环境需要所有者额外确认远端核对', async () => {
  vi.spyOn(functionTestingApi, 'previewFunctionCasePush').mockResolvedValue({ restoreRequired: true, canConfirmNotApplied: true, items: [{ ...row, candidates: [] }] })
  const push = vi.spyOn(functionTestingApi, 'importFunctionTestCasesToZentao').mockResolvedValue({ status: 'success', importedCaseCount: 1 })
  mount()
  await selectTarget()
  await userEvent.click(screen.getByRole('button', { name: '预览并核对' }))
  await screen.findByText('数据库恢复后的远端核对')
  expect(screen.getByRole('button', { name: '确认推送' })).toBeDisabled()
  await userEvent.click(screen.getByRole('checkbox', { name: /项目所有者确认/ }))
  await userEvent.click(screen.getByRole('button', { name: '确认推送' }))
  await waitFor(() => expect(push).toHaveBeenCalledWith('suite', expect.objectContaining({ restoreConfirmed: true })))
})
