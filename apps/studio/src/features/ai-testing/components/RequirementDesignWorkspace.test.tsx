import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterAll, afterEach, beforeAll, beforeEach, expect, it, vi } from 'vitest'
import { MemoryRouter } from 'react-router-dom'
import { TestThemeProvider } from '@/test/TestThemeProvider'
import { api } from '@/services/api'
import { aiTestingApi } from '../api/aiTesting.api'
import { generationCandidatesApi } from '../api/generationCandidates.api'
import { interfaceLibraryApi } from '@/features/interface-library/api/interfaceLibrary.api'
import { generationChainApi } from '../api/generationChain.api'
import { requirementDesignApi } from '../api/requirementDesign.api'
import type { GenerationChain } from '../api/generationChain.api'
import type { ListResponse } from '@/shared/api/request'
import { RequirementDesignWorkspace } from './RequirementDesignWorkspace'

vi.mock('@/domain/projects/hooks/useProjectAccess', () => ({ useProjectAccess: () => ({ can: () => true }) }))
vi.mock('@/features/base-services/components/usePersonalConnectionChoice', () => ({
  usePersonalConnectionChoice: () => ({ choose: async () => 'gl-1', forRequirement: async () => ({}), dialog: null }),
}))
vi.mock('../api/generationChain.api', () => ({
  generationChainApi: {
    overview: vi.fn(), chain: vi.fn(),
  },
}))

function listPayload<T>(items: T[]): ListResponse<T> {
  return Object.assign([...items], { total: items.length, items })
}

function chainWith(kind: GenerationChain['kind'], label: string, configured: boolean): GenerationChain {
  return {
    kind, label, configured, taskId: configured ? `task-${kind}` : undefined, runId: configured ? `run-${kind}` : undefined,
    active: false, busy: false, sourceChanged: false, pendingCandidateCount: configured ? 1 : 0,
    stages: configured ? [{
      stage: 'extracting_text', label: '材料整理', order: 0, state: 'draft', upstreamStages: [],
    }] : [{ stage: 'generate', label: '首阶段', order: 0, state: 'not_started', upstreamStages: [] }],
  }
}

const clients: QueryClient[] = []
const stopFlowDragInJsdom = (event: MouseEvent) => {
  if ((event.target as Element).closest('.react-flow__node button')) event.stopPropagation()
}
// React Flow 量出节点尺寸后才显示节点；jsdom 没有布局引擎，需要补上尺寸。
beforeAll(() => {
  document.addEventListener('mousedown', stopFlowDragInJsdom, true)
  vi.stubGlobal('DOMMatrixReadOnly', class { m22 = 1 })
  vi.stubGlobal('ResizeObserver', class {
    callback: ResizeObserverCallback
    constructor(callback: ResizeObserverCallback) { this.callback = callback }
    observe(target: Element) { queueMicrotask(() => this.callback([{ target, contentRect: { width: 180, height: 100 } } as ResizeObserverEntry], this as unknown as ResizeObserver)) }
    unobserve() {}
    disconnect() {}
  })
})
afterAll(() => { document.removeEventListener('mousedown', stopFlowDragInJsdom, true); vi.unstubAllGlobals() })
afterEach(() => { cleanup(); clients.forEach(client => client.clear()); clients.length = 0; vi.clearAllMocks(); vi.restoreAllMocks() })
beforeEach(() => {
  vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockReturnValue(180)
  vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockReturnValue(100)
  vi.spyOn(globalThis, 'fetch').mockImplementation(() => Promise.resolve(new Response(JSON.stringify({ code: 0, message: 'ok', data: { items: [], total: 0 } }), { headers: { 'Content-Type': 'application/json' } })))
  vi.spyOn(aiTestingApi, 'getCodeRiskTasks').mockResolvedValue(listPayload([]))
  vi.spyOn(interfaceLibraryApi, 'getRequirementSoftwareRepositories').mockResolvedValue(listPayload([]))
  vi.mocked(generationChainApi.overview).mockResolvedValue({
    chains: [chainWith('requirement_analysis', '需求分析', true), chainWith('function', '功能测试', false), chainWith('api', 'API 测试', false), chainWith('ui', 'UI 测试', false)],
  })
})

function mount(onOpenDocument = vi.fn(), canWrite = true) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  clients.push(client)
  render(<TestThemeProvider><QueryClientProvider client={client}><MemoryRouter>
    <RequirementDesignWorkspace requirementId="req" requirementName="登录需求" projectId="project" canWrite={canWrite} onOpenDocument={onOpenDocument} />
  </MemoryRouter></QueryClientProvider></TestThemeProvider>)
  return { onOpenDocument }
}

it('需求详情正文只渲染生成全景，不再包含页签、页头、汇总和运行记录', async () => {
  mount()
  expect(await screen.findByRole('button', { name: '材料整理 · 有候选' })).toBeInTheDocument()
  expect(screen.queryByRole('group', { name: '筛选生成链' })).not.toBeInTheDocument()
  expect(screen.queryByRole('tab')).not.toBeInTheDocument()
  expect(screen.queryByRole('tablist')).not.toBeInTheDocument()
  expect(screen.queryByRole('heading', { name: '需求的生成链' })).not.toBeInTheDocument()
  expect(document.querySelector('.gc-summary')).toBeNull()
  expect(document.querySelector('.ai-requirement-design-history')).toBeNull()
})

it('文档与代码风险从泳道入口打开，未配置 API 链打开统一接口配置', async () => {
  const { onOpenDocument } = mount()
  const user = userEvent.setup()
  await screen.findByRole('button', { name: '材料整理 · 有候选' })

  // 泳道卡片单击打开：需求文档直接打开阅读弹窗，不经过侧栏；代码风险也直接打开。
  await user.click(screen.getByRole('button', { name: /查看需求文档/ }))
  expect(onOpenDocument).toHaveBeenCalledTimes(1)

  await user.click(screen.getByRole('button', { name: /代码风险分析/ }))
  expect(await screen.findByRole('dialog')).toBeInTheDocument()
  await user.keyboard('{Escape}')
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())

  await user.click(screen.getByRole('button', { name: /开始\s*API 测试/ }))
  expect(await screen.findByRole('dialog', { name: '仓库画像 · 接口匹配' })).toBeVisible()
  expect(screen.queryByRole('region', { name: 'API 测试接口' })).not.toBeInTheDocument()
})


it('代码风险弹窗提供发起入口，首次运行自动创建任务并复用本人授权', async () => {
  vi.mocked(interfaceLibraryApi.getRequirementSoftwareRepositories).mockResolvedValue(listPayload([
    { softwareRepositoryId: 'repo-1', softwareRepositoryName: '订单服务', branch: 'dev', baselineBranch: 'main', repository: { instanceUrl: 'https://git.example.com' } } as never,
  ]))
  vi.spyOn(generationCandidatesApi, 'current').mockResolvedValue({
    stage: 'extracting_text', currentToken: 'mat-token', candidateId: 'mat-1', content: '{}', format: 'json', invalidatedAt: null, invalidatedReason: null, active: false,
  })
  vi.spyOn(api, 'getLlmConnections').mockResolvedValue(listPayload([
    { connectionId: 'mine', name: '我的模型', modelId: 'gpt-5', status: 'active' } as never,
  ]))
  vi.spyOn(api, 'getGitlabConnections').mockResolvedValue(listPayload([
    { connectionId: 'gl-1', name: '我的 GitLab', baseUrl: 'https://git.example.com', status: 'active' } as never,
  ]))
  const create = vi.spyOn(aiTestingApi, 'createCodeRiskTask').mockResolvedValue({ taskId: 'risk-task' } as never)
  const run = vi.spyOn(aiTestingApi, 'runCodeRiskTask').mockResolvedValue({ runId: 'risk-run' } as never)
  mount()
  const user = userEvent.setup()
  await screen.findByRole('button', { name: '材料整理 · 有候选' })
  await user.click(screen.getByRole('button', { name: /代码风险分析/ }))
  const start = await within(await screen.findByRole('dialog')).findByRole('button', { name: /发起分析/ })
  await waitFor(() => expect(start).toBeEnabled())
  await user.click(start)
  const confirm = await screen.findByRole('button', { name: '开始分析' })
  await waitFor(() => expect(confirm).toBeEnabled())
  await user.click(confirm)

  await waitFor(() => expect(create).toHaveBeenCalledWith('project', { requirementId: 'req' }))
  await waitFor(() => expect(run).toHaveBeenCalledWith('risk-task', expect.objectContaining({
    llmConnectionId: 'mine', instruction: undefined, triggerType: 'manual',
    gitlabConnectionIds: { 'https://git.example.com': 'gl-1' },
  })))
})

it('需求未关联软件仓库时代码风险入口禁用，原因只在悬停时提示', async () => {
  mount()
  const user = userEvent.setup()
  await screen.findByRole('button', { name: '材料整理 · 有候选' })
  await user.click(screen.getByRole('button', { name: /代码风险分析/ }))
  const dialog = await screen.findByRole('dialog')
  const start = await within(dialog).findByRole('button', { name: /发起分析/ })
  await waitFor(() => expect(start).toBeDisabled())
  const reason = '该需求未关联软件仓库，请先在需求列表完成「关联软件仓库」。'
  expect(screen.queryByText(reason)).not.toBeInTheDocument()
  await user.hover(start.closest('span')!)
  expect(await screen.findByText(reason)).toBeInTheDocument()
})

it('历史需求自动补齐需求分析和功能测试，不打开设置弹窗', async () => {
  vi.mocked(generationChainApi.overview)
    .mockResolvedValueOnce({ chains: [chainWith('requirement_analysis', '需求分析', false), chainWith('function', '功能测试', false)] })
    .mockResolvedValue({ chains: [chainWith('requirement_analysis', '需求分析', true), chainWith('function', '功能测试', true)] })
  const configure = vi.spyOn(requirementDesignApi, 'configure').mockResolvedValue({ taskId: 'task' } as Awaited<ReturnType<typeof requirementDesignApi.configure>>)
  mount()
  await waitFor(() => expect(configure).toHaveBeenCalledTimes(2))
  expect(configure).toHaveBeenCalledWith('req', 'requirement_analysis', { newConfiguration: false })
  expect(configure).toHaveBeenCalledWith('req', 'function', { newConfiguration: false })
  expect(await screen.findAllByRole('button', { name: '材料整理 · 有候选' })).toHaveLength(2)
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
})

it('历史需求补建失败时显示错误并允许重试', async () => {
  vi.mocked(generationChainApi.overview)
    .mockResolvedValueOnce({ chains: [chainWith('requirement_analysis', '需求分析', false)] })
    .mockResolvedValue({ chains: [chainWith('requirement_analysis', '需求分析', true)] })
  const configure = vi.spyOn(requirementDesignApi, 'configure')
    .mockRejectedValueOnce(new Error('网络异常'))
    .mockResolvedValue({ taskId: 'task' } as Awaited<ReturnType<typeof requirementDesignApi.configure>>)
  mount()
  expect(await screen.findByText(/初始化生成流程失败/)).toBeInTheDocument()
  await userEvent.setup().click(screen.getByRole('button', { name: /重\s*试/ }))
  expect(await screen.findByRole('button', { name: '材料整理 · 有候选' })).toBeInTheDocument()
  expect(configure).toHaveBeenCalledTimes(2)
})


it('只读成员不会补建历史需求的生成任务', async () => {
  vi.mocked(generationChainApi.overview).mockResolvedValue({ chains: [chainWith('requirement_analysis', '需求分析', false)] })
  const configure = vi.spyOn(requirementDesignApi, 'configure')
  mount(vi.fn(), false)
  const entry = await screen.findByRole('button', { name: /开始需求分析/ })
  expect(entry).toBeDisabled()
  expect(screen.getByText('等待有编辑权限的成员初始化生成流程')).toBeInTheDocument()
  expect(configure).not.toHaveBeenCalled()
})
