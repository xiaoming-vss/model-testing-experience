import { api } from '@/services/api'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import { TestThemeProvider } from '@/test/TestThemeProvider'
import {
  generationChainApi,
  type UiGenerationRunInputs,
  type UiGenerationSourceOptions,
  type UiGenerationSourceRepository,
} from '../api/generationChain.api'
import { UiGenerationInputsModal } from './UiGenerationInputsModal'

const clients: QueryClient[] = []
afterEach(() => {
  cleanup()
  clients.splice(0).forEach(client => client.clear())
  vi.restoreAllMocks()
})
const browser = { url: 'https://studio.example.test', loginNote: '账号 user，密码 test-pass，验证码 2468' }

async function fillBrowser(user: ReturnType<typeof userEvent.setup>) {
  await user.type(await screen.findByLabelText('测试环境 URL'), browser.url)
  await user.type(screen.getByLabelText('登录说明'), browser.loginNote)
}

function repository(overrides: Partial<UiGenerationSourceRepository> = {}): UiGenerationSourceRepository {
  return {
    repositoryId: 'repo-web',
    pathWithNamespace: 'team/web',
    role: 'frontend',
    confidence: 0.92,
    responsibilitySummary: '管理端前端',
    keyPaths: ['src'],
    branch: 'main',
    commit: 'a1b2c3d4',
    isFrontend: true,
    available: true,
    profileError: '',
    ...overrides,
  }
}

function sourceOptions(): UiGenerationSourceOptions {
  return { currentProfile: { candidateId: 'pv2', label: '当前画像', createdAt: '2026-11-09T10:00:00Z', repositories: [repository()] } }
}

function mount({
  options = sourceOptions(),
  onSubmit = vi.fn(async () => undefined),
  onOpenProfile = vi.fn(),
}: {
  options?: UiGenerationSourceOptions
  onSubmit?: (inputs: UiGenerationRunInputs) => Promise<unknown>
  onOpenProfile?: () => void
} = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  vi.spyOn(api, 'getProjectFunctionTestCases').mockResolvedValue({ items: [{ caseId: 'a', title: '查询' }, { caseId: 'b', title: '保存' }], total: 2 } as never)
  vi.spyOn(api, 'getLlmConnections').mockResolvedValue({ items: [{ status: 'active', connectionId: 'llm', name: '模型' }] } as never)
  vi.spyOn(api, 'getGitlabConnections').mockResolvedValue({ items: [{ status: 'active', connectionId: 'gitlab', name: '源码' }] } as never)
  clients.push(client)
  const onClose = vi.fn()
  render(
    <MemoryRouter><TestThemeProvider>
      <QueryClientProvider client={client}>
        <UiGenerationInputsModal
          projectId="project" requirementId="req"
          sourceOptions={{ data: options, loading: false }}
          onOpenProfile={onOpenProfile}
          onSubmit={onSubmit}
          onClose={onClose}
        />
      </QueryClientProvider>
    </TestThemeProvider></MemoryRouter>,
  )
  return { onClose, onSubmit, onOpenProfile }
}

it('默认使用最新画像版本和唯一前端仓库，提交仓库来源与测试环境', async () => {
  const { onSubmit, onClose } = mount()
  const user = userEvent.setup()
  await waitFor(() => expect(screen.getByRole('button', { name: '下一步：测试环境' })).toBeEnabled())
  expect(screen.getByText('当前已采用')).toBeInTheDocument()
  expect(screen.getByRole('radio', { name: '选择仓库 team/web' })).toBeChecked()
  expect(screen.getByText('a1b2c3d4')).toBeInTheDocument()
  expect(screen.getByText(/启动时使用当前画像冻结的 commit/)).toBeInTheDocument()
  expect(screen.queryByText('源码 ZIP')).not.toBeInTheDocument()
  expect(document.querySelector('input[type="file"]')).toBeNull()
  await user.click(screen.getByRole('button', { name: '下一步：测试环境' }))
  expect(await screen.findByText(/再尝试打开测试环境进行浏览器验证/)).toBeVisible()
  expect(screen.getByLabelText('全选')).toBeChecked()
  await user.click(screen.getByLabelText('保存'))
  await fillBrowser(user)
  await user.click(screen.getByRole('button', { name: '核对并运行' }))
  await user.type(screen.getByLabelText('生成要求（选填）'), '核对登录页')
  expect(screen.queryByText(browser.loginNote)).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: '上一步' }))
  expect(await screen.findByLabelText('测试环境 URL')).toHaveValue(browser.url)
  await user.click(screen.getByRole('button', { name: '核对并运行' }))
  await user.click(await screen.findByRole('button', { name: '开始生成' }))
  await waitFor(() => expect(onSubmit).toHaveBeenCalledWith({
    connectionId: 'llm', gitlabConnectionId: 'gitlab', instruction: '核对登录页',
    uiSurfaceBrowser: browser,
    functionCaseIds: ['a'],
    browserRevision: expect.any(String),
    sourceProfileCandidateId: 'pv2',
    sourceRepositoryId: 'repo-web',
    sourceCommitMode: 'profile',
  }))
  expect(onClose).toHaveBeenCalled()
})

it('当前画像模式只展示已采用画像，不提供历史画像选择', async () => {
  const options = sourceOptions()
  options.currentProfile = { ...options.currentProfile!, candidateId: 'candidate-a' }
  mount({ options })
  await waitFor(() => expect(screen.getByText('当前已采用')).toBeInTheDocument())
  expect(screen.queryByRole('group', { name: '选择仓库画像版本' })).not.toBeInTheDocument()
  expect(screen.getByRole('radio', { name: '选择仓库 team/web' })).toBeChecked()
  expect(screen.getByText(/使用当前画像冻结的 commit/)).toBeInTheDocument()
  expect(screen.getByRole('button', { name: '下一步：测试环境' })).toBeEnabled()
})

it('候选生成使用当前画像并提交独立测试环境', async () => {
  const options = sourceOptions()
  options.currentProfile = { ...options.currentProfile!, candidateId: 'candidate-a' }
  const { onSubmit } = mount({ options })
  const user = userEvent.setup()
  await waitFor(() => expect(screen.getByRole('button', { name: '下一步：测试环境' })).toBeEnabled())
  await user.click(screen.getByRole('button', { name: '下一步：测试环境' }))
  await fillBrowser(user)
  await user.click(screen.getByRole('button', { name: '核对并运行' }))
  await user.click(screen.getByRole('button', { name: '开始生成' }))
  await waitFor(() => expect(onSubmit).toHaveBeenCalledWith(expect.objectContaining({ sourceProfileCandidateId: 'candidate-a', sourceRepositoryId: 'repo-web', uiSurfaceBrowser: browser })))
})

it('多个前端仓库时必须先选择一个才能开始生成', async () => {
  const options = sourceOptions()
  options.currentProfile!.repositories = [
    repository(),
    repository({
      repositoryId: 'repo-admin',
      pathWithNamespace: 'team/admin',
      confidence: 0.7,
      responsibilitySummary: '后台管理',
    }),
  ]
  options.defaultRepositoryId = 'repo-admin'
  const { onSubmit } = mount({ options })
  expect(screen.getByText('推荐').closest('label')).toHaveTextContent('team/admin')
  const user = userEvent.setup()
  expect(screen.getByText('检测到 2 个前端仓库')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: '下一步：测试环境' })).toBeDisabled()
  expect(screen.getByRole('radio', { name: '选择仓库 team/web' })).not.toBeChecked()
  await user.click(screen.getByRole('radio', { name: '选择仓库 team/admin' }))
  await waitFor(() => expect(screen.getByRole('button', { name: '下一步：测试环境' })).toBeEnabled())
  await user.click(screen.getByRole('button', { name: '下一步：测试环境' }))
  await fillBrowser(user)
  await user.click(screen.getByRole('button', { name: '核对并运行' }))
  await user.click(await screen.findByRole('button', { name: '开始生成' }))
  await waitFor(() => expect(onSubmit).toHaveBeenCalledWith(expect.objectContaining({
    sourceRepositoryId: 'repo-admin',
  })))
})

it('没有画像版本时阻止生成并引导去生成仓库画像', async () => {
  const { onOpenProfile } = mount({
    options: { currentProfile: null },
  })
  const user = userEvent.setup()
  expect(await screen.findByText('尚未采用仓库画像')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: '下一步：测试环境' })).toBeDisabled()
  await user.click(screen.getByRole('button', { name: '去生成仓库画像' }))
  expect(onOpenProfile).toHaveBeenCalled()
})

it('可以切换最新 HEAD 并检查分支更新', async () => {
  vi.spyOn(generationChainApi, 'uiSourceCheck').mockResolvedValue({
    pinnedCommit: 'a1b2c3d4',
    currentCommit: 'fffffff',
    branch: 'main',
    changed: true,
  })
  const { onSubmit } = mount()
  const user = userEvent.setup()
  await waitFor(() => expect(screen.getByRole('button', { name: '下一步：测试环境' })).toBeEnabled())
  await user.click(screen.getByRole('radio', { name: '使用分支最新 HEAD' }))
  expect(screen.getByText(/启动时解析该分支最新 HEAD/)).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: '检查更新' }))
  expect(await screen.findByText('分支已有新提交')).toBeInTheDocument()
  expect(generationChainApi.uiSourceCheck).toHaveBeenCalledWith('req', {
    profileCandidateId: 'pv2',
    repositoryId: 'repo-web',
    pinnedCommit: 'a1b2c3d4',
  })
  await user.click(screen.getByRole('button', { name: '下一步：测试环境' }))
  await fillBrowser(user)
  await user.click(screen.getByRole('button', { name: '核对并运行' }))
  await user.click(await screen.findByRole('button', { name: '开始生成' }))
  await waitFor(() => expect(onSubmit).toHaveBeenCalledWith(expect.objectContaining({
    sourceCommitMode: 'latest',
  })))
})

it('检查更新失败时显示接口错误并保留当前选择', async () => {
  vi.spyOn(generationChainApi, 'uiSourceCheck').mockRejectedValue(
    new Error('未找到所选仓库的 GitLab 个人授权，请先配置'),
  )
  const { onSubmit } = mount()
  const user = userEvent.setup()
  await waitFor(() => expect(screen.getByRole('button', { name: '下一步：测试环境' })).toBeEnabled())
  await user.click(screen.getByRole('button', { name: '检查更新' }))
  expect(await screen.findByText('未找到所选仓库的 GitLab 个人授权，请先配置')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: '下一步：测试环境' })).toBeEnabled()
  expect(onSubmit).not.toHaveBeenCalled()
})

it('不可用仓库即使出现在默认配置中也不推荐', async () => {
  const options = sourceOptions()
  options.defaultRepositoryId = 'repo-web'
  options.currentProfile!.repositories = [repository({ available: false, confidence: null })]
  mount({ options })
  expect(await screen.findByRole('radio', { name: '选择仓库 team/web' })).toBeDisabled()
  expect(screen.queryByText('推荐')).not.toBeInTheDocument()
  expect(screen.getByRole('button', { name: '下一步：测试环境' })).toBeDisabled()
})
