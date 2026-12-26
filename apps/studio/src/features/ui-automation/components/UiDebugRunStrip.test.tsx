import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { UiTestCaseRun } from '@/services/api'
import { buildUiStepSnapshots } from '../utils/detailRunView'
import { UiDebugRunStrip } from './UiDebugRunStrip'

afterEach(cleanup)

function renderStrip(run: UiTestCaseRun | null) {
  const onRefresh = vi.fn()
  render(<QueryClientProvider client={new QueryClient()}>
    <UiDebugRunStrip run={run} snapshots={buildUiStepSnapshots(run?.stepResults ?? [])}
      viewportText="1280×720" screenshotText="失败时截图" refreshing={false} onRefresh={onRefresh} />
  </QueryClientProvider>)
  return onRefresh
}

describe('UiDebugRunStrip', () => {
  it('未运行时保留配置并提示启动调试', () => {
    renderStrip(null)
    expect(screen.getByText('尚未运行')).toBeTruthy()
    expect(screen.getByText('点击右上角「独立调试运行」开始执行')).toBeTruthy()
    expect(screen.getByText('1280×720')).toBeTruthy()
    expect(screen.getByText('失败时截图')).toBeTruthy()
    expect(screen.queryByRole('button')).toBeNull()
  })

  it('显示通过数、运行 ID、零耗时和 Trace 下载操作，允许刷新', () => {
    const refresh = renderStrip({
      runId: 'run-123', status: 'success', durationMs: 0, tracePath: 'trace.zip',
      stepResults: [{ status: 'success' }, { status: 'success' }],
    })
    expect(screen.getByText('通过 · 2/2 步')).toBeTruthy()
    expect(screen.getByTitle('run-123').textContent).toBe('run-123')
    expect(screen.getByText('0 ms')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Trace' })).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: /刷\s*新/ }))
    expect(refresh).toHaveBeenCalledOnce()
  })

  it('失败和跳过的步骤仅计入总数', () => {
    renderStrip({ status: 'failed', stepResults: [{ status: 'success' }, { status: 'failed' }, { status: 'skipped' }] })
    expect(screen.getByText('失败 · 1/3 步')).toBeTruthy()
    expect(screen.queryByText('Trace')).toBeNull()
  })
})
