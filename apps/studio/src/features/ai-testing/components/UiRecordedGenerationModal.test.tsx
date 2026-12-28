import { TestThemeProvider } from '@/test/TestThemeProvider'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, expect, it, vi } from 'vitest'
import { api } from '@/services/api'
import { generationCandidatesApi } from '../api/generationCandidates.api'
import { UiRecordedGenerationModal, type UiRecordedRetry } from './UiRecordedGenerationModal'

afterEach(() => { cleanup(); vi.restoreAllMocks() })

function mount(withProfile = false, retry?: UiRecordedRetry) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
  vi.spyOn(api, 'getLlmConnections').mockResolvedValue({ items: [{ connectionId: 'llm', status: 'active' }] } as never)
  const gitlab = vi.spyOn(api, 'getGitlabConnections').mockResolvedValue({ items: [{ connectionId: 'git', status: 'active' }] } as never)
  vi.spyOn(api, 'getApiEnvironments').mockResolvedValue({ items: [
    { kind: 'api', environmentId: 'bad', isDefault: true }, { kind: 'ui', environmentId: 'ui', name: '测试', baseUrl: 'https://qa.test' },
  ] } as never)
  vi.spyOn(api, 'getProjectFunctionTestCases').mockResolvedValueOnce({ total: 4, items: [
    { caseId: 'a', title: '查看', suiteName: '测试集', module: '查询' }, { caseId: 'invalid', title: '失效', invalidatedAt: 'yesterday' },
  ] } as never).mockResolvedValueOnce({ total: 4, items: [
    { caseId: 'b', title: '操作', module: '维护', content: { steps: [{ action: '创建项目' }] } },
    { caseId: 'other', title: '其他需求', requirementId: 'other' },
  ] } as never)
  const result = { attemptId: 'attempt', requestId: 'id', replayed: false }
  const run = vi.spyOn(generationCandidatesApi, 'runRecordedUi').mockResolvedValue(result)
  const rerun = vi.spyOn(generationCandidatesApi, 'retryRecordedUiCases').mockResolvedValue(result)
  const onStarted = vi.fn()
  render(<MemoryRouter><TestThemeProvider><QueryClientProvider client={client}>
    <UiRecordedGenerationModal projectId="project" requirementId="req" onClose={vi.fn()} onStarted={onStarted} retry={retry}
      sourceOptions={{ loading: false, data: { currentProfile: withProfile ? {
        label: '画像', candidateId: 'profile', createdAt: '', repositories: [{
          repositoryId: 'web', pathWithNamespace: 'team/web', role: 'fullstack', available: true, isFrontend: false,
          commit: 'abcd', branch: 'main', keyPaths: [], confidence: 1, responsibilitySummary: '', profileError: '',
        }],
      } : null } }} />
  </QueryClientProvider></TestThemeProvider></MemoryRouter>)
  return { gitlab, run, rerun, onStarted }
}

it('纯浏览器模式跨页选择有效用例，按搜索结果切换分组且无需 GitLab', async () => {
  const { run, gitlab, onStarted } = mount()
  await waitFor(() => expect(screen.getByRole('dialog', { name: '录制式 UI 用例生成' })).toBeVisible())
  expect(await screen.findByText(/所选用例涉及写操作/)).toBeInTheDocument()
  expect(screen.getByText(/已选 2 \/ 2/)).toBeInTheDocument()
  expect(screen.getByText(/https:\/\/qa.test/)).toBeInTheDocument()
  fireEvent.change(screen.getByLabelText('搜索功能用例'), { target: { value: '维护' } })
  fireEvent.click(screen.getByLabelText('维护'))
  expect(screen.queryByText(/所选用例涉及写操作/)).toBeNull()
  const hint = screen.getByRole('textbox', { name: '探索提示（选填）' })
  await waitFor(() => expect(hint).toBeVisible())
  expect(hint).toHaveAttribute('maxlength', '1000')
  expect(screen.queryByLabelText('生成要求（选填）')).toBeNull()
  fireEvent.change(hint, { target: { value: ' 先筛选待采集的任务 ' } })
  fireEvent.click(screen.getByText('开始录制'))
  await waitFor(() => expect(onStarted).toHaveBeenCalledWith('attempt'))
  expect(gitlab).not.toHaveBeenCalled()
  expect(run).toHaveBeenCalledWith('req', expect.objectContaining({
    functionCaseIds: ['a'], environmentId: 'ui', connectionId: 'llm', writeMode: 'read_only',
    sourceRepositoryId: null, gitlabConnectionId: '', ephemeralLoginNote: null, instruction: '先筛选待采集的任务',
  }))
})

it('提交失败后仅改变探索提示的首尾空白时复用请求 ID，修改内容后生成新 ID', async () => {
  const { run, onStarted } = mount()
  run.mockRejectedValueOnce(new Error('请求超时')).mockRejectedValueOnce(new Error('再次超时'))
  const button = screen.getByRole('button', { name: '开始录制' })
  await waitFor(() => expect(button).toBeEnabled())
  const hint = screen.getByLabelText('探索提示（选填）')
  fireEvent.change(hint, { target: { value: '任务中心' } })
  fireEvent.click(button)
  expect(await screen.findByText('请求超时')).toBeVisible()
  fireEvent.change(hint, { target: { value: ' 任务中心 ' } })
  fireEvent.click(button)
  expect(await screen.findByText('再次超时')).toBeVisible()
  fireEvent.change(hint, { target: { value: '任务中心 → 视频采集' } })
  fireEvent.click(button)
  await waitFor(() => expect(onStarted).toHaveBeenCalledWith('attempt'))
  const [first, repeated, changed] = run.mock.calls.map(([, body]) => body.requestId)
  expect(first).toBeTruthy()
  expect(repeated).toBe(first)
  expect(changed).toBeTruthy()
  expect(changed).not.toBe(first)
})

it('绑定画像 commit，写操作需要明确确认', async () => {
  const { run } = mount(true)
  expect(await screen.findByText(/team\/web · main · abcd/)).toBeInTheDocument()
  fireEvent.click(screen.getByLabelText('允许测试环境写操作'))
  const button = screen.getByRole('button', { name: '开始录制' })
  expect(button).toBeDisabled()
  fireEvent.click(await screen.findByLabelText(/我确认该测试环境/))
  await waitFor(() => expect(button).toBeEnabled())
  fireEvent.click(button)
  expect(run).toHaveBeenCalledWith('req', expect.objectContaining({
    sourceProfileCandidateId: 'profile', sourceRepositoryId: 'web', sourceCommitMode: 'profile',
    gitlabConnectionId: 'git', writeMode: 'allow_write', functionCaseIds: ['a', 'b'],
  }))
})

it('关闭仓库后清除授权和绑定', async () => {
  const { run } = mount(true)
  await screen.findByText(/已选 2 \/ 2/)
  fireEvent.click(screen.getByRole('switch', { name: '参考仓库源码' }))
  fireEvent.click(screen.getByText('开始录制'))
  expect(run).toHaveBeenCalledWith('req', expect.objectContaining({
    sourceProfileCandidateId: null, sourceRepositoryId: null, gitlabConnectionId: '',
  }))
})

it('重试展示阻塞原因，分开发送探索提示和临时登录说明，并限定用例和候选令牌', async () => {
  const { rerun } = mount(false, { candidateId: 'candidate', expectedCandidateToken: 'token', ids: ['b'], artifact: {
    schemaVersion: 'ui_recorded_cases/1.0', environmentId: 'ui', environmentName: '测试', baseUrl: 'https://qa.test',
    writeMode: 'read_only', sourceRepository: null, cases: [{
      functionCaseId: 'b', functionCaseTitle: '查看采集任务', module: '任务中心', name: '查看任务',
      status: 'blocked', coverage: 'excluded', limitations: [], blockingCategory: 'locator_ambiguous',
      blockingReason: '在真机采集页面未找到视频任务', repairRounds: 0, stepsJson: [], stepMapping: [], replay: null,
      metrics: { exploreDurationMs: 100, replayDurationMs: 0, llmCalls: 1, sourceFilesRead: 0, cacheHits: 0 },
    }],
  } })
  const button = screen.getByRole('button', { name: '开始重试' })
  await waitFor(() => expect(button).toBeEnabled())
  await waitFor(() => expect(screen.getByText('在真机采集页面未找到视频任务')).toBeVisible())
  expect(screen.getByText('查看采集任务')).toBeVisible()
  fireEvent.change(screen.getByRole('textbox', { name: '探索提示（选填）' }), { target: { value: ' 任务中心 → 视频采集 ' } })
  fireEvent.click(screen.getByText('高级选项'))
  fireEvent.change(screen.getByLabelText('临时登录说明'), { target: { value: ' 临时说明 ' } })
  fireEvent.click(button)
  expect(rerun).toHaveBeenCalledWith('req', 'candidate', expect.objectContaining({
    expectedCandidateToken: 'token', functionCaseIds: ['b'], instruction: '任务中心 → 视频采集', ephemeralLoginNote: '临时说明',
  }))
  expect(api.getProjectFunctionTestCases).not.toHaveBeenCalled()
})

it('快捷切换写操作后，必须手动确认当前测试环境才能开始录制', async () => {
  const { run } = mount()
  const submit = screen.getByRole('button', { name: '开始录制' })
  await waitFor(() => expect(submit).toBeEnabled())
  fireEvent.click(screen.getByRole('button', { name: /允许写操作/ }))
  const confirm = screen.getByLabelText(/我确认该测试环境/)
  expect(confirm).not.toBeChecked()
  expect(submit).toBeDisabled()
  fireEvent.click(submit)
  expect(run).not.toHaveBeenCalled()
  fireEvent.click(confirm)
  expect(submit).toBeEnabled()
})

it('启用源码时高级选项可收起并保留仓库选择和登录说明', async () => {
  mount(true)
  const toggle = screen.getByRole('button', { name: /高级选项/ })
  fireEvent.change(screen.getByLabelText('临时登录说明'), { target: { value: '临时说明' } })
  fireEvent.click(toggle)
  expect(screen.queryByLabelText('临时登录说明')).toBeNull()
  expect(screen.queryByLabelText('前端仓库')).toBeNull()
  expect(toggle).toHaveAttribute('aria-expanded', 'false')
  fireEvent.click(toggle)
  expect(toggle).toHaveAttribute('aria-expanded', 'true')
  expect(screen.getByLabelText('临时登录说明')).toHaveValue('临时说明')
  await waitFor(() => expect(screen.getByText(/team\/web · main · abcd/)).toBeVisible())
})
