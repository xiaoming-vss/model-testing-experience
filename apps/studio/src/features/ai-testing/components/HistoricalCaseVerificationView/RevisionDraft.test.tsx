import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { api } from '@/services/api'
import { HistoricalCaseVerificationView } from './index'
import { analysis, frozenInput } from './__fixtures__/historicalCaseVerification'

vi.mock('@/domain/projects/hooks/useProjectRequirementOptions', () => ({
  useProjectRequirementOptions: () => ({ requirementNameMap: new Map() }),
}))

afterEach(() => { cleanup(); vi.restoreAllMocks() })

const draft = { caseId: 'case-a', title: '管理员第 3 次登录失败时锁定', module: '登录安全', preconditions: ['已有两次失败'], steps: [{ action: '输入错误密码', expected: '账号锁定' }] }
function setup(onChange?: (value: string) => void) {
  vi.spyOn(api, 'getProjectFunctionTestSuites').mockResolvedValue([] as never)
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={client}><HistoricalCaseVerificationView projectId="p" onChange={onChange}
    content={JSON.stringify({ ...analysis, schemaVersion: '0.3', drafts: [draft] })} materialContent={JSON.stringify(frozenInput)} /></QueryClientProvider>)
  fireEvent.click(screen.getByRole('button', { name: /管理员第 3 次密码校验失败后可重试/ }))
  return within(screen.getByRole('region', { name: '历史用例修改草稿' }))
}

it('核验详情只展示原文和草稿，不提供独立入库操作', () => {
  const panel = setup()
  expect(panel.getByText(draft.title)).toBeVisible()
  expect(panel.getByText('可以继续重试，账号未锁定。')).toBeVisible()
  expect(panel.queryByRole('button')).toBeNull()
})

it('编辑仅更新候选草稿，保留原用例编号和核验内容', () => {
  const change = vi.fn()
  const panel = setup(change)
  fireEvent.change(panel.getByLabelText('步骤 1 · 预期'), { target: { value: '账号锁定 15 分钟' } })
  const result = JSON.parse(change.mock.calls[0][0])
  expect(result.drafts).toEqual([{ ...draft, steps: [{ ...draft.steps[0], expected: '账号锁定 15 分钟' }] }])
  expect(result.batches).toEqual(analysis.batches)
})
