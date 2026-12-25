import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { UiTestCaseRun } from '@/services/api'
import { buildUiStepSnapshots } from '../utils/detailRunView'
import { UiDebugSideInspector } from './UiDebugSideInspector'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const run: UiTestCaseRun = {
  status: 'failed',
  stepResults: [
    { orderNo: 7, stepName: '校验标题', status: 'failed', keyword: 'assert_text', errorMessage: '内容不符' },
    { orderNo: 2, stepName: '打开页面', status: 'success', keyword: 'open' },
  ],
  usedVariables: [{ orderNo: 7, name: 'token', secret: true, value: 'private-value' }],
  variableWrites: [
    { orderNo: 2, name: 'page', previousValue: 'A', value: 'B' },
    { orderNo: 99, name: 'count', created: true, value: '0' },
  ],
  testDataFiles: [{ stepNumber: 2, filename: 'input.csv', version: 3 }],
  snapshot: { suite: { viewportWidth: 1024 } },
  tracePath: 'trace.zip',
}

function setup(record: UiTestCaseRun | null = run) {
  const onSelectStepIndex = vi.fn()
  const props = { run: record, snapshots: buildUiStepSnapshots(record?.stepResults ?? []), onSelectStepIndex }
  const { rerender } = render(<UiDebugSideInspector {...props} activeIndex={0} />)
  return { onSelectStepIndex, select: (index: number) => rerender(<UiDebugSideInspector {...props} activeIndex={index} />) }
}

function openTab(name: RegExp) {
  fireEvent.click(screen.getByRole('tab', { name }))
}

describe('UiDebugSideInspector', () => {
  it('过滤后按原步骤定位，复制可见日志和汇总', () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    vi.stubGlobal('navigator', { clipboard: { writeText } })
    const { onSelectStepIndex, select } = setup()
    const log = within(screen.getByRole('log', { name: '执行日志' }))
    expect(log.getByRole('button', { name: /打开页面/ }).getAttribute('aria-current')).toBe('step')
    fireEvent.click(screen.getByRole('button', { name: 'error' }))
    expect(log.queryByText('[info]')).toBeNull()
    expect(log.getByText('[done]')).toBeTruthy()
    const error = log.getByRole('button', { name: /校验标题/ })
    fireEvent.click(error)
    expect(onSelectStepIndex).toHaveBeenCalledWith(1)
    select(1)
    expect(error.getAttribute('aria-current')).toBe('step')
    fireEvent.click(screen.getByRole('button', { name: '复制执行日志' }))
    expect(writeText).toHaveBeenCalledWith('[error] assert_text("校验标题") 失败 · 内容不符\n[done] 测试用例执行完成，共 2 步，通过 1 步，失败 1 步。')
  })

  it('变量脱敏，按序号同步选择，未匹配的写回只读', () => {
    const { onSelectStepIndex, select } = setup()
    openTab(/运行变量/)
    expect(screen.getByText('1/2')).toBeTruthy()
    const vars = within(screen.getByLabelText('运行变量详情'))
    expect(vars.getByText('********')).toBeTruthy()
    expect(vars.queryByText('private-value')).toBeNull()
    expect(vars.getByText('A → B')).toBeTruthy()
    expect(vars.getByText('新建 → 0')).toBeTruthy()
    expect(vars.queryByRole('button', { name: /count/ })).toBeNull()
    const used = vars.getByRole('button', { name: /token/ })
    const write = vars.getByRole('button', { name: /page/ })
    expect(write.getAttribute('aria-current')).toBe('step')
    fireEvent.click(used)
    expect(onSelectStepIndex).toHaveBeenCalledWith(1)
    select(1)
    expect(used.getAttribute('aria-current')).toBe('step')
    fireEvent.click(write)
    expect(onSelectStepIndex).toHaveBeenLastCalledWith(0)
  })

  it('快照包含格式化配置、测试数据和 Trace', () => {
    setup()
    openTab(/运行快照/)
    expect(screen.getByText(/viewportWidth/).textContent).toBe(JSON.stringify(run.snapshot?.suite, null, 2))
    expect(screen.getByText('第 2 步 · input.csv · v3')).toBeTruthy()
    expect(screen.getByRole('button', { name: '下载 Trace' })).toBeTruthy()
  })

  it('无运行时分别展示空态', () => {
    setup(null)
    expect(screen.getByText('还没有可显示的日志')).toBeTruthy()
    openTab(/运行变量/)
    expect(screen.getByText('本次运行没有变量记录')).toBeTruthy()
    openTab(/运行快照/)
    expect(screen.getByText('本次运行没有快照数据')).toBeTruthy()
  })
})
