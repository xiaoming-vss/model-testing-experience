import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import type { UiRecordedCaseItem } from '../api/uiRecorded.contract'
import { canImportRecording } from '../utils/uiRecorded'
import { UiRecordedReviewView } from './UiRecordedReviewView'

afterEach(cleanup)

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
  const onShowRaw = vi.fn()
  render(<UiRecordedReviewView onRetry={onRetry} onShowRaw={onShowRaw} artifact={{
    schemaVersion: 'ui_recorded_cases/1.0', environmentId: 'env', environmentName: '测试 A', baseUrl: 'https://example.test',
    sourceRepository: null, writeMode: 'read_only', cases: [item,
      { ...item, functionCaseId: 'b', functionCaseTitle: '新增', status: 'blocked', coverage: 'excluded',
        blockingCategory: 'write_mode_required', blockingReason: '无法提交', replay: null, limitations: ['未验证保存'] },
      mismatch, { ...item, functionCaseId: 'd', status: 'partial', coverage: 'partial' }, incomplete],
  }} />)
  expect(screen.getByText(/3 条用例可在采用后导入（含 1 条当前环境断言未通过/)).toBeVisible()
  expect(screen.getByText('纯浏览器 · 未参考源码')).toBeVisible()
  expect(screen.getByText('部分覆盖 1')).toBeVisible()
  expect(screen.getByText(/预期 · 显示列表/)).toBeVisible()
  expect(screen.getByText(/#1 进入首页/)).toBeVisible()
  expect(screen.getByText(/125 ms .*有 Trace .*有截图/)).toBeVisible()
  fireEvent.click(screen.getByText('新增'))
  expect(screen.getByText('需要写权限')).toBeVisible()
  expect(screen.getByText(/未验证保存/)).toBeVisible()
  fireEvent.click(screen.getByText('重试此用例'))
  expect(onRetry).toHaveBeenCalledWith(['b'])
  fireEvent.click(screen.getByText('更新'))
  expect(screen.getByText('更新失败')).toBeVisible()
  expect(screen.getByText(/所有步骤和定位器均已录制，可导入/)).toBeVisible()
  expect(screen.getByText(/断言是否通过以正式执行结果为准/)).toBeVisible()
  fireEvent.click(screen.getByText('重试此用例'))
  expect(onRetry).toHaveBeenLastCalledWith(['c'])
  fireEvent.click(screen.getByText('更新中断'))
  expect(screen.queryByText(/所有步骤和定位器均已录制/)).not.toBeInTheDocument()
  fireEvent.click(screen.getByText(/重试失败用例/))
  expect(onRetry).toHaveBeenLastCalledWith(['b', 'e'])
  fireEvent.click(screen.getByText('查看 YAML'))
  expect(onShowRaw).toHaveBeenCalledOnce()
})
