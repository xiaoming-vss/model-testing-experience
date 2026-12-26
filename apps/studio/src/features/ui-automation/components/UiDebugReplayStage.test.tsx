import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { buildUiStepSnapshots } from '../utils/detailRunView'
import { UiDebugReplayStage } from './UiDebugReplayStage'

vi.mock('@/shared/components/files/StoredFile', () => ({
  StoredImage: ({ src, alt }: { src: string; alt: string }) => <img src={src} alt={alt} />,
}))

afterEach(cleanup)

const emptyProps = { run: null, snapshots: [], activeIndex: 0, onActiveIndexChange: vi.fn() }
const snapshots = buildUiStepSnapshots([
  { orderNo: 1, stepName: '打开页面', status: 'success' },
  {
    orderNo: 5, stepName: '登录', keyword: 'click', status: 'failed',
    screenshotPath: '/login.png', durationMs: 45, errorMessage: '未找到登录按钮',
  },
  { stepName: '验证结果', status: 'skipped' },
])

describe('UiDebugReplayStage', () => {
  it('无运行记录时可发起调试，并遵守调试权限', () => {
    const onStartDebug = vi.fn()
    const { rerender } = render(<UiDebugReplayStage {...emptyProps} onStartDebug={onStartDebug} />)

    expect(screen.getByText('还没有调试运行记录，点击开始对当前用例发起一次独立调试运行')).toBeInTheDocument()
    expect(screen.getByText('0 / 0')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '立即调试运行' })).toBeDisabled()
    rerender(<UiDebugReplayStage {...emptyProps} onStartDebug={onStartDebug} canDebug />)
    fireEvent.click(screen.getByRole('button', { name: '立即调试运行' }))
    expect(onStartDebug).toHaveBeenCalledTimes(1)
  })

  it.each([
    ['running', '调试运行中，等待步骤执行完成…'],
    ['failed', '本次运行还没有步骤结果'],
  ] as const)('运行状态为 %s 时展示对应的空态', (status, message) => {
    render(<UiDebugReplayStage {...emptyProps} run={{ status }} />)
    expect(screen.getByText(message)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '立即调试运行' })).toBeNull()
  })

  it('显示失败步骤的截图、耗时与错误，按快照索引切换步骤', () => {
    const onActiveIndexChange = vi.fn()
    render(
      <UiDebugReplayStage
        run={{ status: 'failed' }} snapshots={snapshots} activeIndex={1} onActiveIndexChange={onActiveIndexChange}
      />,
    )

    expect(screen.getByRole('img', { name: '登录 的截图' })).toHaveAttribute('src', '/login.png')
    expect(screen.getByText('Step 5: click（登录）')).toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveTextContent('未找到登录按钮')
    expect(screen.getAllByText('45ms')).toHaveLength(2)
    expect(screen.getByText('2 / 3')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '跳转到第 5 步 登录' })).toHaveAttribute('aria-current', 'step')

    fireEvent.click(screen.getByRole('button', { name: '下一步' }))
    fireEvent.click(screen.getByRole('button', { name: '上一步' }))
    fireEvent.click(screen.getByRole('button', { name: '跳转到第 3 步 验证结果' }))
    expect(onActiveIndexChange.mock.calls).toEqual([[2], [0], [2]])
  })

  it('没有截图时提示截图配置，并禁用首尾越界操作', () => {
    render(<UiDebugReplayStage {...emptyProps} run={{ status: 'success' }} snapshots={snapshots.slice(0, 1)} />)
    expect(screen.getByText('该步骤没有截图，可在测试集运行配置里改用「每个步骤后截图」')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '上一步' })).toBeDisabled()
    expect(screen.getByRole('button', { name: '下一步' })).toBeDisabled()
  })
})
