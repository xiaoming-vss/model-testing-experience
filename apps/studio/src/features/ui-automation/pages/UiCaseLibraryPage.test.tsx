import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { useWorkbenchStore } from '@/domain/projects/store/workbench.store'
import { api } from '@/services/api'
import { UiCaseLibraryPage } from './UiCaseLibraryPage'

vi.mock('@/domain/projects/hooks/useProjectAccess', () => ({ useProjectAccess: () => ({ can: () => true }) }))
vi.mock('../hooks/useUiCaseOptions', () => ({ useUiCaseOptions: () => ({ repositories: [], requirements: [] }) }))
const list = <T,>(items: T[]) => Object.assign([...items], { items, total: items.length })
const link = {
  linkId: 'link', uiCaseId: 'ui', functionCaseId: 'fc', functionCaseTitle: '密码登录', functionCaseModule: '认证',
  requirementId: null, requirementName: null, functionCaseInvalidated: false, coverage: 'partial' as const,
  source: 'manual' as const, limitations: '缺少短信校验', needsReview: true, reviewReason: '上游内容已变更',
  reviewedAt: null, createdAt: '', updatedAt: '',
}
const item = {
  caseId: 'ui', name: '登录检查', projectId: 'project', module: '认证', requirementId: null, softwareRepositoryId: null,
  softwareRepositoryName: null, requirementName: null, stepCount: 1, invalidatedAt: null, functionLinks: [link],
  suiteRefCount: 1, createdAt: '', updatedAt: '', stepsJson: [{ keyword: 'open', stepName: '打开登录页' }],
  suiteRefs: [{ itemId: 'item', suiteId: 'suite', suiteName: '冒烟', enabled: true, orderNo: 1 }],
}

beforeEach(() => {
  useWorkbenchStore.setState({ activeProjectId: 'project' })
  vi.spyOn(api, 'listProjectUiCases').mockResolvedValue(list([item]))
  vi.spyOn(api, 'getProjectUiCaseSummary').mockResolvedValue({
    total: 1, unboundCount: 0, needsReviewCount: 1, invalidatedCount: 0, modules: [{ name: '认证', count: 1 }],
  })
  vi.spyOn(api, 'getUiCase').mockResolvedValue(item)
  vi.spyOn(api, 'getApiEnvironments').mockResolvedValue(list([]))
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <MemoryRouter><Routes>
      <Route path="/" element={<UiCaseLibraryPage />} />
      <Route path="/ui-cases/ui" element={<div>步骤编辑工作区</div>} />
    </Routes></MemoryRouter>
  </QueryClientProvider>)
})
afterEach(() => { cleanup(); vi.restoreAllMocks() })

it('按项目汇总筛选，行内编辑直达独立页面', async () => {
  await screen.findByText('登录检查')
  fireEvent.click(screen.getByText('上游变更待复核'))
  await waitFor(() => expect(api.listProjectUiCases).toHaveBeenLastCalledWith('project', expect.objectContaining({ bindingStatus: 'needs_review', page: 1 })))
  fireEvent.click(await screen.findByLabelText('编辑 登录检查'))
  expect(await screen.findByText('步骤编辑工作区')).toBeInTheDocument()
  expect(api.getUiCase).not.toHaveBeenCalled()
})

it('点击行预览步骤与引用，复核上游变更并保存限制', async () => {
  const review = vi.spyOn(api, 'reviewUiCaseFunctionLink').mockResolvedValue(link)
  const update = vi.spyOn(api, 'updateUiCaseFunctionLink').mockResolvedValue(link)
  fireEvent.click((await screen.findByText('登录检查')).closest('tr')!)
  const drawer = within(await screen.findByRole('dialog'))
  expect(await drawer.findByText('打开登录页')).toBeInTheDocument()
  expect(drawer.getByText('编辑步骤')).toHaveAttribute('href', '/ui-cases/ui')
  expect(drawer.getByText(/冒烟/)).toHaveAttribute('href', '/ui-automation/suites/suite')
  expect(drawer.getByText('独立调试运行').closest('button')).toBeDisabled()
  fireEvent.click(drawer.getByText('确认已复核'))
  await waitFor(() => expect(review).toHaveBeenCalledWith('ui', 'link'))
  await waitFor(() => expect(drawer.getByLabelText('覆盖限制')).toBeEnabled())
  fireEvent.change(drawer.getByLabelText('覆盖限制'), { target: { value: '仅正常场景' } })
  fireEvent.click(drawer.getByText('保存限制'))
  await waitFor(() => expect(update).toHaveBeenCalledWith('ui', 'link', { limitations: '仅正常场景' }))
})

it('点击名称从抽屉绑定其他功能用例', async () => {
  const add = vi.spyOn(api, 'addUiCaseFunctionLink').mockResolvedValue(link)
  vi.spyOn(api, 'getProjectFunctionTestCases').mockResolvedValue(list([{ title: '退出登录', caseId: 'fc2' }]))
  fireEvent.click(await screen.findByText('登录检查'))
  fireEvent.click(await screen.findByText('绑定功能用例'))
  fireEvent.click(await screen.findByLabelText('退出登录'))
  fireEvent.click(screen.getByText('确认绑定'))
  await waitFor(() => expect(add).toHaveBeenCalledWith('ui', { functionCaseId: 'fc2', coverage: 'full', limitations: '' }))
})
