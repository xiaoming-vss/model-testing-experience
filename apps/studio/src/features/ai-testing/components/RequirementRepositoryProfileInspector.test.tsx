import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { TestThemeProvider } from '@/test/TestThemeProvider'
import type { RequirementRepositoryProfileWorkspace } from '../hooks/useRequirementRepositoryProfileWorkspace'
import { RequirementRepositoryProfileInspector } from './RequirementRepositoryProfileInspector'

afterEach(cleanup)

const view = (candidateId: string) => ({
  candidateId,
  label: `候选 ${candidateId.slice(0, 8)}`,
  resultYaml: '{}',
  createdAt: '2026-11-26T17:25:00Z',
})

function workspace(isCurrent: boolean) {
  const adopt = vi.fn()
  return {
    value: {
      profileCandidateMode: true,
      materialCandidateMode: true,
      currentMaterialAvailable: true,
      selectedCandidateId: 'aaaaaaaa-1111',
      selectedProfileView: view('aaaaaaaa-1111'),
      latestProfileView: view('aaaaaaaa-1111'),
      candidateViews: [view('aaaaaaaa-1111'), view('bbbbbbbb-2222')],
      candidateSummaries: [
        { candidateId: 'aaaaaaaa-1111', disposition: 'available' },
        { candidateId: 'bbbbbbbb-2222', disposition: 'available' },
      ],
      selectedCandidate: { candidateId: 'aaaaaaaa-1111', disposition: 'available', isCurrent, currentAttemptId: 'attempt-1' },
      currentProfile: { candidateId: isCurrent ? 'aaaaaaaa-1111' : null, currentToken: 'token' },
      currentProfileLoading: false,
      currentProfileError: null,
      candidatePage: 1, candidatePageSize: 20, candidateTotal: 2,
      setCandidatePage: vi.fn(), setSelectedCandidateId: vi.fn(), refresh: vi.fn(),
      bindings: [], bindingsLoading: false,
      candidateViewsLoading: false, candidateViewsError: null, busy: false,
      adopt: { mutate: adopt, isPending: false },
      dispose: { mutate: vi.fn(), isPending: false },
      start: { mutate: vi.fn(), isPending: false },
      runDisabledReason: undefined,
      personalLlm: { dialog: null }, personalGitlab: { dialog: null },
    } as unknown as RequirementRepositoryProfileWorkspace,
    adopt,
  }
}

it('未采用时候选列在「其他候选」，采用动作在底部操作 dock', () => {
  const state = workspace(false)
  render(<TestThemeProvider>
    <RequirementRepositoryProfileInspector workspace={state.value} canAdopt canDispose canGenerate />
  </TestThemeProvider>)

  expect(screen.getByText('其他候选')).toBeInTheDocument()
  expect(screen.getByRole('group', { name: '选择仓库画像候选' })).toBeInTheDocument()
  expect(screen.getByText('候选 bbbbbbbb')).toBeInTheDocument()
  expect(screen.getByText('当前无采用内容')).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: '采用' }))
  expect(state.adopt).toHaveBeenCalledOnce()
})

it('已采用画像标成当前，不出现采用 dock', () => {
  const state = workspace(true)
  render(<TestThemeProvider>
    <RequirementRepositoryProfileInspector workspace={state.value} canAdopt canDispose canGenerate />
  </TestThemeProvider>)

  expect(screen.getByText('当前采用')).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: '采用' })).not.toBeInTheDocument()
  expect(screen.getByText('其他候选')).toBeInTheDocument()
})

it('没有审核权限时采用操作不可用', () => {
  const state = workspace(false)
  render(<TestThemeProvider>
    <RequirementRepositoryProfileInspector workspace={state.value} canDispose canGenerate />
  </TestThemeProvider>)

  expect(screen.getByRole('button', { name: '采用' })).toBeDisabled()
})
