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
  expect(await screen.findByText(/所选用例涉及写操作/)).toBeInTheDocument()
  expect(screen.getByText(/已选 2 \/ 2/)).toBeInTheDocument()
  expect(screen.getByText(/https:\/\/qa.test/)).toBeInTheDocument()
  fireEvent.change(screen.getByLabelText('搜索功能用例'), { target: { value: '维护' } })
  fireEvent.click(screen.getByLabelText('维护'))
  expect(screen.queryByText(/所选用例涉及写操作/)).toBeNull()
  fireEvent.click(screen.getByText('开始录制'))
  await waitFor(() => expect(onStarted).toHaveBeenCalledWith('attempt'))
  expect(gitlab).not.toHaveBeenCalled()
  expect(run).toHaveBeenCalledWith('req', expect.objectContaining({
    functionCaseIds: ['a'], environmentId: 'ui', connectionId: 'llm', writeMode: 'read_only',
    sourceRepositoryId: null, gitlabConnectionId: '', ephemeralLoginNote: null,
  }))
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

it('重试只发送指定用例和对应候选令牌', async () => {
  const { rerun } = mount(false, { candidateId: 'candidate', expectedCandidateToken: 'token', ids: ['b'], artifact: {
    schemaVersion: 'ui_recorded_cases/1.0', environmentId: 'ui', environmentName: '测试', baseUrl: 'https://qa.test',
    writeMode: 'read_only', sourceRepository: null, cases: [],
  } })
  const button = screen.getByRole('button', { name: '开始重试' })
  await waitFor(() => expect(button).toBeEnabled())
  fireEvent.change(screen.getByLabelText('临时登录说明'), { target: { value: ' 临时说明 ' } })
  fireEvent.click(button)
  expect(rerun).toHaveBeenCalledWith('req', 'candidate', expect.objectContaining({
    expectedCandidateToken: 'token', functionCaseIds: ['b'], ephemeralLoginNote: '临时说明',
  }))
  expect(api.getProjectFunctionTestCases).not.toHaveBeenCalled()
})
