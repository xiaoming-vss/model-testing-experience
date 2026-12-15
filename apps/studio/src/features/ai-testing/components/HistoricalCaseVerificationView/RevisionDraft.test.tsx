import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { api } from '@/services/api'
import { historyDraftsApi } from '../../api/historyDrafts.api'
import { HistoricalCaseVerificationView } from './index'
import { analysis, frozenInput } from './__fixtures__/historicalCaseVerification'

vi.mock('@/domain/projects/hooks/useProjectRequirementOptions', () => ({
  useProjectRequirementOptions: () => ({ requirementNameMap: new Map() }),
}))

afterEach(() => { cleanup(); vi.restoreAllMocks() })

const draft = { caseId: 'case-a', title: '管理员第 3 次登录失败时锁定', module: '登录安全', preconditions: ['已有两次失败'], steps: [{ action: '输入错误密码', expected: '账号锁定' }] }
const scope = { requirementId: 'req-new', candidateId: 'c1', currentToken: 'token', writable: true }

function setup(writable = true) {
  vi.spyOn(api, 'getProjectFunctionTestSuites').mockResolvedValue([] as never)
  vi.spyOn(historyDraftsApi, 'decisions').mockResolvedValue([])
  const decide = vi.spyOn(historyDraftsApi, 'decide').mockImplementation(async (_, row) => ({ caseId: row.caseId, resultSnapshotId: 'snap', action: row.action }))
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={client}><HistoricalCaseVerificationView projectId="p" scope={{ ...scope, writable }}
    content={JSON.stringify({ ...analysis, schemaVersion: '0.3', drafts: [draft] })} materialContent={JSON.stringify(frozenInput)} /></QueryClientProvider>)
  fireEvent.click(screen.getByRole('button', { name: /管理员第 3 次密码校验失败后可重试/ }))
  return decide
}

it('逐字段比较，切换档案不丢失编辑，确认后仅提交这一条', async () => {
  const decide = setup()
  const panel = within(await screen.findByRole('region', { name: '历史用例修改草稿' }))
  expect(panel.getByText(draft.title)).toBeVisible()
  expect(panel.getByText('可以继续重试，账号未锁定。')).toBeVisible()
  fireEvent.click(await panel.findByText('编辑草稿'))
  fireEvent.change(panel.getByLabelText('步骤 1 · 预期'), { target: { value: '账号锁定 15 分钟' } })
  fireEvent.click(screen.getByRole('button', { name: /管理员锁定 15 分钟后自动解锁/ }))
  expect(screen.queryByText('编辑草稿')).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: /管理员第 3 次密码校验失败后可重试/ }))
  expect(screen.getByDisplayValue('账号锁定 15 分钟')).toBeVisible()
  fireEvent.click(screen.getByText('编辑后采用'))
  expect(decide).not.toHaveBeenCalled()
  fireEvent.click(await screen.findByText('确认更新'))
  expect(await screen.findByText('已更新正式用例')).toBeVisible()
  expect(decide).toHaveBeenCalledWith(scope, { action: 'apply', caseId: 'case-a', caseSnapshotId: 'case-a-snap-1',
    edited: { module: draft.module, title: draft.title, preconditions: draft.preconditions, steps: [{ action: '输入错误密码', expected: '账号锁定 15 分钟' }] } })
})

it('保留原用例不提交草稿内容', async () => {
  const decide = setup()
  fireEvent.click(await screen.findByText('保留原用例'))
  fireEvent.click(await screen.findByText('确认保留'))
  expect(await screen.findByText('已保留原用例')).toBeVisible()
  expect(decide).toHaveBeenCalledWith(scope, { action: 'keep', caseId: 'case-a', caseSnapshotId: 'case-a-snap-1' })
})

it('只读成员可以看差异但不能审核', async () => {
  setup(false)
  expect(await screen.findByText(draft.title)).toBeVisible()
  expect(screen.queryByText('采用修改')).toBeNull()
  expect(screen.queryByText('编辑草稿')).toBeNull()
})
