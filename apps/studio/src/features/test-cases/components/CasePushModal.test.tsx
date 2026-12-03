import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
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
  render(<MemoryRouter><QueryClientProvider client={client}><CasePushModal projectId="project" suiteId="suite" caseIds={caseIds} count={caseIds.length} onClose={vi.fn()} /></QueryClientProvider></MemoryRouter>)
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

it('读取禅道执行失败时提示配置个人 Token', async () => {
  vi.mocked(zentaoMcpApi.resources).mockRejectedValue(new Error('请在基础服务的禅道 MCP 中配置本人的 Token'))
  mount()
  expect(await screen.findByText('无法读取禅道执行')).toBeInTheDocument()
  expect(screen.getByText('请在基础服务的禅道 MCP 中配置本人的 Token')).toBeInTheDocument()
  expect(screen.getByRole('link', { name: '去基础服务配置' })).toHaveAttribute('href', '/base-services?tab=mcp')
})

it('同名用例没有默认覆盖选项，显式选择后才可提交', async () => {
  vi.spyOn(functionTestingApi, 'previewFunctionCasePush').mockResolvedValue({ canConfirmNotApplied: access.role === 'owner', items: [row] })
  const push = vi.spyOn(functionTestingApi, 'importFunctionTestCasesToZentao').mockResolvedValue({ status: 'success', importedCaseCount: 1, items: [{ caseId: 'case', status: 'success', remoteCaseId: 41 }] })
  mount()
  expect(screen.getByTitle('测试集「当前测试集」')).toHaveTextContent('测试集「当前测试集」')
  await selectTarget()
  await userEvent.click(screen.getByRole('button', { name: '预览并核对' }))
  await screen.findByText('登录成功')
  expect(screen.getByRole('button', { name: '确认推送' })).toBeDisabled()
  expect(screen.getByText('1 条同名用例待核对')).toBeInTheDocument()
  await userEvent.click(screen.getByRole('radio', { name: '绑定 #41' }))
  await userEvent.click(screen.getByRole('button', { name: '确认推送' }))
  await waitFor(() => expect(push).toHaveBeenCalledWith('suite', expect.objectContaining({ executionId: 20, storyId: 30, choices: { case: 41 }, requestId: expect.any(String) })))
})

it('默认聚焦同名候选，切换到全部可按名称搜索并保留选择', async () => {
  vi.spyOn(functionTestingApi, 'previewFunctionCasePush').mockResolvedValue({
    canConfirmNotApplied: true,
    items: [
      { ...row, caseId: 'case-login', title: '登录成功' },
      { ...row, caseId: 'case-logout', title: '退出登录', candidates: [] },
    ],
  })
  mount()
  await selectTarget()
  await userEvent.click(screen.getByRole('button', { name: '预览并核对' }))
  await screen.findByText('登录成功')
  expect(screen.queryByText('退出登录')).not.toBeInTheDocument()
  expect(screen.getByRole('radio', { name: '同名候选 1' })).toBeChecked()
  await userEvent.click(screen.getByRole('radio', { name: '绑定 #41' }))
  await userEvent.click(screen.getByText('全部用例 2'))
  const search = screen.getByRole('textbox', { name: '搜索用例名称' })
  await userEvent.type(search, '退出')
  expect(screen.getByText('退出登录')).toBeInTheDocument()
  expect(screen.queryByText('登录成功')).not.toBeInTheDocument()
  await userEvent.click(screen.getByText('同名候选 1'))
  expect(screen.getByRole('radio', { name: '绑定 #41' })).toBeChecked()
  expect(screen.queryByText('退出登录')).not.toBeInTheDocument()
  expect(screen.getByRole('button', { name: '确认推送' })).toBeEnabled()
})

it('预览失败使用全局轻提示，不在弹窗内堆叠错误条', async () => {
  vi.spyOn(functionTestingApi, 'previewFunctionCasePush').mockRejectedValue(new Error('资源不存在'))
  mount()
  await selectTarget()
  await userEvent.click(screen.getByRole('button', { name: '预览并核对' }))
  await waitFor(() => expect(notify.error).toHaveBeenCalledWith({ title: '操作未完成', description: '资源不存在' }))
  expect(screen.queryByText('操作未完成')).not.toBeInTheDocument()
})

it('批量新建覆盖分页外候选，并保留选定的远端编号与稳定映射', async () => {
  const undecided = Array.from({ length: 20 }, (_, index) => ({
    ...row, caseId: `undecided-${index}`, title: `候选用例 ${index + 1}`,
  }))
  vi.spyOn(functionTestingApi, 'previewFunctionCasePush').mockResolvedValue({ items: [
    { ...row, candidates: [...row.candidates, { id: 43, title: row.title }] },
    { ...row, caseId: 'mapped', title: '稳定映射', mappedRemoteCaseId: 42 },
    ...undecided,
  ] })
  const push = vi.spyOn(functionTestingApi, 'importFunctionTestCasesToZentao').mockResolvedValue({ status: 'success', importedCaseCount: 22 })
  mount(['case', 'mapped', ...undecided.map(item => item.caseId)])
  await selectTarget()
  await userEvent.click(screen.getByRole('button', { name: '预览并核对' }))
  await userEvent.click(await screen.findByRole('combobox', { name: '绑定禅道用例：登录成功' }))
  await userEvent.click(await screen.findByText('绑定 #43 · 登录成功'))
  expect(screen.queryByText('候选用例 20')).not.toBeInTheDocument()
  const bulk = screen.getByRole('button', { name: '待核对项全部新建' })
  await userEvent.click(bulk)
  expect(bulk).toBeDisabled()
  const stats = within(screen.getByLabelText('预计推送方式'))
  expect(stats.getByText('新建').parentElement).toHaveTextContent('新建20')
  expect(stats.getByText('更新').parentElement).toHaveTextContent('更新1')
  expect(stats.getByText('绑定').parentElement).toHaveTextContent('绑定1')
  await userEvent.click(screen.getByRole('button', { name: '确认推送' }))
  await waitFor(() => expect(push).toHaveBeenCalledWith('suite', expect.objectContaining({
    choices: { case: 43, mapped: 42, ...Object.fromEntries(undecided.map(item => [item.caseId, 0])) },
  })))
})

it('切换执行会清空已选需求，重新选择前不能预览', async () => {
  vi.mocked(zentaoMcpApi.resources).mockImplementation(async (_projectId, kind, parentId) => list(kind === 'executions'
    ? [{ id: '20', name: '迭代一' }, { id: '21', name: '迭代二' }]
    : parentId === '20' ? [{ id: '30', name: '需求一' }] : [{ id: '31', name: '需求二' }]) as never)
  const preview = vi.spyOn(functionTestingApi, 'previewFunctionCasePush').mockResolvedValue({ items: [{ ...row, candidates: [] }] })
  mount()
  await selectTarget()
  const next = screen.getByRole('button', { name: '预览并核对' })
  expect(next).toBeEnabled()
  await userEvent.click(screen.getByRole('combobox', { name: '禅道执行' }))
  await userEvent.click(await screen.findByText('迭代二 (21)', { selector: '.ant-select-item-option-content' }))
  expect(next).toBeDisabled()
  expect(preview).not.toHaveBeenCalled()
  await userEvent.click(screen.getByRole('combobox', { name: '禅道需求' }))
  await userEvent.click(await screen.findByText('需求二 (31)', { selector: '.ant-select-item-option-content' }))
  await userEvent.click(next)
  await screen.findByText('登录成功')
  expect(preview).toHaveBeenCalledWith('suite', expect.objectContaining({ executionId: 21, storyId: 31 }))
  expect(screen.getByRole('radio', { name: '全部用例 1' })).toBeChecked()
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
  vi.spyOn(functionTestingApi, 'previewFunctionCasePush').mockResolvedValue({ canConfirmNotApplied: access.role === 'owner', items: [
    row,
    { ...row, caseId: 'blocked-candidate', title: '同名用例有未决写入', operation: { caseId: 'blocked-candidate', status: 'pending' } },
    { ...row, caseId: 'blocked', title: '稳定映射有未决写入', candidates: [], mappedRemoteCaseId: 41, operation: { caseId: 'blocked', operationId: 'operation', status: 'uncertain' } },
  ] })
  const reconcile = vi.spyOn(functionTestingApi, 'reconcileFunctionCasePush').mockResolvedValue({ status: 'success', remoteCaseId: 41 })
  mount()
  await selectTarget()
  await userEvent.click(screen.getByRole('button', { name: '预览并核对' }))
  await screen.findByText('存在未决写入，暂不能推送')
  await userEvent.click(screen.getByRole('button', { name: '待核对项全部新建' }))
  expect(screen.getByText('2 条存在未决写入')).toBeInTheDocument()
  expect(screen.getByText('新建', { selector: 'dt' }).parentElement).toHaveTextContent('新建1')
  expect(screen.getByRole('button', { name: '确认推送' })).toBeDisabled()
  await userEvent.click(screen.getByText('全部用例 3'))
  await userEvent.type(screen.getByRole('textbox', { name: '搜索用例名称' }), '稳定映射')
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
