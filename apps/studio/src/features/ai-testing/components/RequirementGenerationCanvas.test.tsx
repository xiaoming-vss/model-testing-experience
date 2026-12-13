import { act, cleanup, render } from '@testing-library/react'
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest'
import { TestThemeProvider } from '@/test/TestThemeProvider'
import type { GenerationChain } from '../api/generationChain.api'
import { RequirementGenerationCanvas } from './RequirementGenerationCanvas'

const chain: GenerationChain = {
  kind: 'api', label: 'API 测试', configured: true, taskId: 'task', runId: 'run',
  active: false, busy: false, sourceChanged: false, pendingCandidateCount: 0,
  stages: [
    { stage: 'interface_extract', label: '接口配置提取', order: 0, state: 'not_started', upstreamStages: [] },
    { stage: 'api_design', label: '接口用例设计', order: 1, state: 'not_started', upstreamStages: ['interface_extract'] },
  ],
}

// jsdom 没有布局，React Flow 需要这些量测值才能算出节点尺寸。
const observers: ResizeObserverCallback[] = []
beforeAll(() => {
  vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockReturnValue(180)
  vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockReturnValue(100)
  vi.stubGlobal('DOMMatrixReadOnly', class { m22 = 1 })
  Object.defineProperty(Element.prototype, 'getTotalLength', { configurable: true, value: () => 32 })
  vi.stubGlobal('ResizeObserver', class {
    callback: ResizeObserverCallback
    constructor(callback: ResizeObserverCallback) { this.callback = callback; observers.push(callback) }
    observe() {}
    unobserve() {}
    disconnect() {}
  })
})

afterEach(() => {
  cleanup()
  observers.length = 0
})

const transformOf = () => document.querySelector<HTMLElement>('.react-flow__viewport')?.style.transform ?? ''
const scaleOf = (transform: string) => Number(transform.match(/scale\(([\d.]+)\)/)?.[1] ?? /matrix\(([\d.]+)/.exec(transform)?.[1] ?? NaN)

function renderCanvas() {
  return render(
    <TestThemeProvider>
      <div style={{ width: 1200, height: 700 }}>
        <RequirementGenerationCanvas canWrite chains={[chain]} special={null} sourceSelected={null}
          onSelectSource={() => {}} onOpenStage={() => {}} onOpenSpecial={() => {}} onInitialize={() => {}} />
      </div>
    </TestThemeProvider>,
  )
}

describe('RequirementGenerationCanvas', () => {
  it('容器尺寸变化后重新适配视口，而不是保留旧缩放', async () => {
    const { container } = renderCanvas()
    const frame = container.querySelector<HTMLElement>('.gc-canvas-frame')
    expect(frame).not.toBeNull()
    const observer = observers.at(-1)
    expect(observer).toBeTypeOf('function')
    let width = 1200
    let height = 700
    Object.defineProperty(frame, 'clientWidth', { configurable: true, get: () => width })
    Object.defineProperty(frame, 'clientHeight', { configurable: true, get: () => height })

    await act(async () => { observer?.([{ target: frame as Element, contentRect: { width, height } } as ResizeObserverEntry], {} as ResizeObserver) })
    const wide = transformOf()
    expect(wide).not.toBe('')

    // 窗口变窄：应该按新宽度重新计算间距和缩放，而不是把最右侧分组留在画布外。
    width = 640
    height = 520
    await act(async () => { observer?.([{ target: frame as Element, contentRect: { width, height } } as ResizeObserverEntry], {} as ResizeObserver) })
    const narrow = transformOf()
    expect(narrow).not.toBe(wide)
    expect(scaleOf(narrow)).toBeLessThan(scaleOf(wide))

    // 同一尺寸重复通知不叠加缩放。
    await act(async () => { observer?.([{ target: frame as Element, contentRect: { width, height } } as ResizeObserverEntry], {} as ResizeObserver) })
    expect(transformOf()).toBe(narrow)
  })
})
