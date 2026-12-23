import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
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
  caseId: 'ui', name: '登录检查', projectId: 'project', module: '', requirementId: null, softwareRepositoryId: null,
  softwareRepositoryName: null, requirementName: null, stepCount: 1, invalidatedAt: null, functionLinks: [link],
  suiteRefCount: 1, createdAt: '', updatedAt: '', stepsJson: [{ keyword: 'open', stepName: '打开登录页' }],
  suiteRefs: [{ itemId: 'item', suiteId: 'suite', suiteName: '冒烟', enabled: true, orderNo: 1 }],
}

beforeEach(() => {
  useWorkbenchStore.setState({ activeProjectId: 'project' })
  vi.spyOn(api, 'listProjectUiCases').mockResolvedValue(list([item]))
  vi.spyOn(api, 'getProjectUiCaseSummary').mockResolvedValue({
    total: 1, unboundCount: 0, needsReviewCount: 1, invalidatedCount: 0, modules: [{ name: '', count: 1 }],
  })
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <MemoryRouter><Routes>
      <Route path="/" element={<UiCaseLibraryPage />} />
      <Route path="/ui-cases/ui" element={<div>步骤编辑工作区</div>} />
    </Routes></MemoryRouter>
  </QueryClientProvider>)
})
afterEach(() => { cleanup(); vi.restoreAllMocks() })

it('空模块显示为未分组并支持按汇总和模块筛选', async () => {
  await screen.findByText('登录检查')
  expect(screen.getAllByText('未分组').length).toBeGreaterThanOrEqual(2)
  expect(screen.getByText('未关联')).toBeInTheDocument()
  fireEvent.click(screen.getByText('上游变更待复核'))
  await waitFor(() => expect(api.listProjectUiCases).toHaveBeenLastCalledWith('project', expect.objectContaining({ bindingStatus: 'needs_review', page: 1 })))
  fireEvent.click(screen.getByRole('button', { name: /未分组/ }))
  await waitFor(() => expect(api.listProjectUiCases).toHaveBeenLastCalledWith('project', expect.objectContaining({ module: '', page: 1 })))
})

it('点击用例行直接进入详情编辑页', async () => {
  fireEvent.click((await screen.findByText('登录检查')).closest('tr')!)
  expect(await screen.findByText('步骤编辑工作区')).toBeInTheDocument()
})

it('点击用例名称和行内编辑按钮直接进入详情编辑页', async () => {
  fireEvent.click(await screen.findByRole('button', { name: '登录检查' }))
  expect(await screen.findByText('步骤编辑工作区')).toBeInTheDocument()
})
