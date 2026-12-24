import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import type { UiRecordedCaseItem } from '../api/uiRecorded.contract'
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

it('对照功能预期与 UI 步骤，展示证据并单条或批量重试', () => {
  const onRetry = vi.fn()
  const onShowRaw = vi.fn()
  render(<UiRecordedReviewView onRetry={onRetry} onShowRaw={onShowRaw} artifact={{
    schemaVersion: 'ui_recorded_cases/1.0', environmentId: 'env', environmentName: '测试 A', baseUrl: 'https://example.test',
    sourceRepository: null, writeMode: 'read_only', cases: [item,
      { ...item, functionCaseId: 'b', functionCaseTitle: '新增', status: 'blocked', coverage: 'excluded',
        blockingCategory: 'write_mode_required', blockingReason: '无法提交', replay: null, limitations: ['未验证保存'] },
      { ...item, functionCaseId: 'c', functionCaseTitle: '更新', status: 'suspected_defect',
        replay: { ...item.replay!, status: 'failed', failedStepOrder: 1, errorMessage: '更新失败' } },
      { ...item, functionCaseId: 'd', status: 'partial', coverage: 'partial' }],
  }} />)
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
  fireEvent.click(screen.getByText(/重试失败用例/))
  expect(onRetry).toHaveBeenCalledWith(['b', 'c'])
  fireEvent.click(screen.getByText('查看 YAML'))
  expect(onShowRaw).toHaveBeenCalledOnce()
})
