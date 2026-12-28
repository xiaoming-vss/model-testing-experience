import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { message } from '@/shared/utils/feedback'
import type { UiRecordedCaseItem } from '../api/uiRecorded.contract'
import { canImportRecording } from '../utils/uiRecorded'
import { UiRecordedReviewView } from './UiRecordedReviewView'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

const item: UiRecordedCaseItem = {
  functionCaseId: 'a', functionCaseTitle: '打开列表', module: '项目', name: '验证列表', status: 'verified',
  coverage: 'full', limitations: [], blockingCategory: null, blockingReason: null, repairRounds: 0,
  stepsJson: [{ orderNo: 1, stepName: '进入首页', keyword: 'open' }],
  stepMapping: [{ sourceStepNo: 1, sourceAction: '打开页面', sourceExpected: '显示列表', mappedStepOrders: [1],
    expectationCoverage: [{ quote: '列表', status: 'covered', stepOrder: 1, reason: '' }] }],
  replay: { status: 'success', runId: 'run', durationMs: 125, failedStepOrder: null, errorMessage: '', tracePath: 'trace',
    stepResults: [{ orderNo: 1, status: 'success', screenshotPath: 'shot' }] },
  metrics: { exploreDurationMs: 100, replayDurationMs: 125, llmCalls: 2, sourceFilesRead: 0, cacheHits: 0 },
}

const mismatch: UiRecordedCaseItem = {
  ...item, functionCaseId: 'c', functionCaseTitle: '更新', status: 'suspected_defect',
  replay: { ...item.replay!, status: 'failed', failedStepOrder: 1, errorMessage: '更新失败' },
}
const incomplete: UiRecordedCaseItem = {
  ...mismatch, functionCaseId: 'e', functionCaseTitle: '更新中断', coverage: 'excluded',
}

it('仅允许导入成功回放的用例或录制完整的疑似缺陷用例', () => {
  expect(canImportRecording(mismatch)).toBe(true)
  expect(canImportRecording({ ...mismatch, coverage: 'partial', replay: null })).toBe(true)
  expect(canImportRecording(incomplete)).toBe(false)
  expect(canImportRecording({ ...mismatch, stepsJson: [] })).toBe(false)
  expect(canImportRecording({ ...item, coverage: 'excluded' })).toBe(false)
  expect(canImportRecording({ ...item, replay: mismatch.replay })).toBe(false)
})

it('对照功能预期与 UI 步骤，展示证据并单条或批量重试', () => {
  const onRetry = vi.fn()
  render(<UiRecordedReviewView onRetry={onRetry} artifact={{
    schemaVersion: 'ui_recorded_cases/1.0', environmentId: 'env', environmentName: '测试 A', baseUrl: 'https://example.test',
    sourceRepository: null, writeMode: 'read_only', cases: [item,
      { ...item, functionCaseId: 'b', functionCaseTitle: '新增', status: 'blocked', coverage: 'excluded',
        blockingCategory: 'write_mode_required', blockingReason: '无法提交', replay: null, stepMapping: [], limitations: ['未验证保存'] },
      mismatch, { ...item, functionCaseId: 'd', status: 'partial', coverage: 'partial' }, incomplete],
  }} />)
  expect(screen.getByText('3/5 可导入')).toBeVisible()
  expect(screen.getByText(/预期 · 显示列表/)).toBeVisible()
  expect(screen.getByText('进入首页')).toBeVisible()
  expect(screen.getByText('有 Trace')).toBeVisible()
  expect(screen.getByText('有截图')).toBeVisible()
  fireEvent.click(screen.getByText('新增'))
  expect(screen.getByText('需要写权限')).toBeVisible()
  expect(screen.getByText(/未验证保存/)).toBeVisible()
  fireEvent.click(screen.getByText('重试此用例'))
  expect(onRetry).toHaveBeenCalledWith(['b'])
  fireEvent.click(screen.getByText('更新'))
  expect(screen.getByText('更新失败')).toBeVisible()
  expect(screen.queryByText(/所有步骤和定位器均已录制/)).not.toBeInTheDocument()
  fireEvent.click(screen.getByText('重试此用例'))
  expect(onRetry).toHaveBeenLastCalledWith(['c'])
  fireEvent.click(screen.getByText('更新中断'))
  expect(screen.queryByText(/所有步骤和定位器均已录制/)).not.toBeInTheDocument()
  fireEvent.click(screen.getByText(/重试失败用例/))
  expect(onRetry).toHaveBeenLastCalledWith(['b', 'e'])
  // Switch detail tabs
  fireEvent.click(screen.getByRole('button', { name: /独立回放证据/ }))
  expect(screen.getByText('截图')).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: /录制步骤脚本/ }))
  expect(screen.getByText('定位器')).toBeVisible()
})

it('单条用例时自动隐藏左侧用例列表，避免空占宽度', () => {
  render(<UiRecordedReviewView artifact={{
    schemaVersion: 'ui_recorded_cases/1.0', environmentId: 'env', environmentName: '测试 A', baseUrl: 'https://example.test',
    sourceRepository: null, writeMode: 'read_only', cases: [item],
  }} />)
  expect(screen.queryByRole('navigation', { name: '录制用例' })).toBeNull()
  expect(screen.getByText('验证列表')).toBeVisible()
})

it('疑似缺陷且阻塞原因与回放报错重复时去重，保留导入说明并将报错下沉到失败步骤行内', () => {
  const duplicateError = 'Locator.wait_for: Timeout 8000ms exceeded.'
  render(<UiRecordedReviewView artifact={{
    schemaVersion: 'ui_recorded_cases/1.0', environmentId: 'env', environmentName: '测试 A', baseUrl: 'https://example.test',
    sourceRepository: null, writeMode: 'allow_write',
    cases: [{
      ...mismatch,
      blockingReason: duplicateError,
      replay: {
        ...mismatch.replay!,
        failedStepOrder: 1,
        errorMessage: duplicateError,
        stepResults: [{ orderNo: 1, status: 'failed', errorMessage: duplicateError, screenshotPath: 'shot' }],
      },
    }],
  }} />)

  expect(screen.getByText('所有步骤和定位器均已录制，可在采用后导入（当前环境断言未通过，已保留预期断言，以正式执行结果为准）')).toBeVisible()
  // Error message is rendered once (inline under step #1), not duplicated in stacked banners
  expect(screen.getAllByText(duplicateError)).toHaveLength(1)
  expect(screen.getByText('回放失败 #1')).toBeVisible()
  expect(screen.getByText('独立回放失败')).toBeVisible()

  // Inline shortcut switches to replay evidence tab
  fireEvent.click(screen.getByRole('button', { name: /查看回放证据/ }))
  expect(screen.getByText('截图')).toBeVisible()
})

function review(cases: UiRecordedCaseItem[]) {
  return <UiRecordedReviewView onRetry={vi.fn()} artifact={{
    schemaVersion: 'ui_recorded_cases/1.0', environmentId: 'env', environmentName: '测试 A', baseUrl: 'https://example.test',
    sourceRepository: null, writeMode: 'read_only', cases,
  }} />
}

it('状态筛选无结果时不再展示或允许重试隐藏的用例', async () => {
  render(review([item, incomplete]))
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '按状态筛选' }))
  fireEvent.click(await screen.findByText('已阻塞 (0)'))
  expect(screen.getByText('当前条件下无匹配用例')).toBeVisible()
  expect(screen.queryByText('验证列表')).toBeNull()
  expect(screen.queryByRole('button', { name: /重试/ })).toBeNull()
})

it('探索阻塞未进入回放时，列表、详情和证据均显示未执行且不显示耗时', () => {
  const blocked: UiRecordedCaseItem = {
    ...incomplete, status: 'blocked', blockingCategory: 'auth',
    replay: { ...item.replay!, status: 'not_run', durationMs: 0, tracePath: '', stepResults: [] },
  }
  render(review([blocked, item]))
  expect(screen.getByText('独立回放 · 未执行')).toBeVisible()
  expect(screen.queryByText(/not_run|^0 ms$/)).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: /独立回放证据.*未执行/ }))
  expect(screen.getByText('未进入独立回放验证阶段')).toBeVisible()
})

it('单条用例根据录制完整性说明能否导入', () => {
  const { rerender } = render(review([item]))
  expect(screen.getByText('可在采用后导入')).toBeVisible()
  rerender(review([incomplete]))
  expect(screen.getByText('不可导入')).toBeVisible()
  rerender(review([{ ...item, status: 'blocked' }]))
  expect(screen.getByText('不可导入')).toBeVisible()
})

it('保留用例级覆盖限制，只有步骤中已展示的原因会被去重', () => {
  render(review([{
    ...item, limitations: [' 未验证分页 ', '未验证保存'],
    stepMapping: [{
      ...item.stepMapping[0],
      expectationCoverage: [{ quote: '列表', status: 'uncovered', stepOrder: null, reason: '未验证分页' }],
    }],
  }]))
  expect(screen.getAllByText(/未验证分页/)).toHaveLength(1)
  expect(screen.getByText('覆盖限制 · 未验证保存')).toBeVisible()
})

it('复制回放日志被拒绝时只显示失败提示，重试成功才提示已复制', async () => {
  const writeText = vi.fn().mockRejectedValueOnce(new Error('denied')).mockResolvedValueOnce(undefined)
  vi.stubGlobal('navigator', Object.assign(Object.create(navigator), { clipboard: { writeText } }))
  const error = vi.spyOn(message, 'error').mockImplementation(vi.fn())
  const success = vi.spyOn(message, 'success').mockImplementation(vi.fn())
  render(review([mismatch]))
  const copy = screen.getByRole('button', { name: '复制日志' })
  fireEvent.click(copy)
  await waitFor(() => expect(error).toHaveBeenCalled())
  expect(success).not.toHaveBeenCalled()
  expect(screen.queryByText('已复制')).toBeNull()
  fireEvent.click(copy)
  await waitFor(() => expect(success).toHaveBeenCalledWith('已复制'))
  expect(writeText).toHaveBeenCalledWith('更新失败')
})
