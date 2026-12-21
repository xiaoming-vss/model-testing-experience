import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { generationCandidatesApi } from '../api/generationCandidates.api'
import { FunctionalReviewDraft } from './FunctionalReviewDraft'

vi.mock('@/domain/projects/hooks/useProjectAccess', () => ({ useProjectAccess: () => ({ can: () => true }) }))
vi.mock('@/shared/utils/toast', () => ({ notify: { success: vi.fn() } }))
vi.mock('../api/generationCandidates.api', () => ({ generationCandidatesApi: { reviewDraft: vi.fn(), run: vi.fn() } }))
afterEach(cleanup)

it('只读预览未审核正文，按原试生成来源继续审核，不发送客户端正文', async () => {
  const source = { chainKind: 'function', stage: 'case_names', sourceKind: 'candidate', candidateId: 'c', snapshotId: 's', expectedCandidateToken: 'v' } as const
  vi.mocked(generationCandidatesApi.reviewDraft).mockResolvedValue({
    partial: false, attemptId: 'a', generationMode: 'trial', connectionId: 'm', instruction: '', sourceSelections: [source],
    cases: [{ case_id: 'id', case_title: '测试登录', case_module: '登录', precondition: [], test_steps: ['提交'], expected_results: ['成功'] }],
  })
  vi.mocked(generationCandidatesApi.run).mockResolvedValue({ requestId: 'r', attemptId: 'b', replayed: false })
  render(<QueryClientProvider client={new QueryClient()}><FunctionalReviewDraft projectId="p" requirementId="req" attemptId="a" /></QueryClientProvider>)
  expect(generationCandidatesApi.reviewDraft).not.toHaveBeenCalled()
  fireEvent.click(screen.getByText('查看草稿'))
  fireEvent.click(await screen.findByText('测试登录'))
  expect(screen.getByText('预期 成功')).toBeInTheDocument()
  expect(screen.queryByText('采用')).not.toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: /继续审核/ }))
  await waitFor(() => expect(generationCandidatesApi.run).toHaveBeenCalledWith('req', 'function', 'detailed_cases', {
    resumeReviewId: 'a', requestId: expect.any(String), generationMode: 'trial', connectionId: 'm', instruction: '', sourceSelections: [source],
  }))
})
