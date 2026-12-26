import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest'
import { TestThemeProvider } from '@/test/TestThemeProvider'
import type { GenerationChain } from '../api/generationChain.api'
import { RequirementGenerationCanvas } from './RequirementGenerationCanvas'

const chain: GenerationChain = {
  kind: 'api', label: 'API 测试', configured: true, taskId: 'task', runId: 'run',
  active: false, busy: false, pendingCandidateCount: 0,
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
  it('UI 分组只显示录制生成阶段，点击进入对应工作区', () => {
    const onOpenStage = vi.fn()
    const ui: GenerationChain = {
      kind: 'ui', label: 'UI 测试', configured: true, candidateMode: true, pendingCandidateCount: 0,
      stages: [{ stage: 'ui_yaml', label: 'UI 录制生成', order: 0, state: 'not_started', upstreamStages: [] }],
    }
    const { container } = render(<TestThemeProvider>
      <RequirementGenerationCanvas canWrite chains={[ui]} special={null} sourceSelected={null}
        onSelectSource={() => {}} onOpenStage={onOpenStage} onOpenSpecial={() => {}} onInitialize={() => {}} />
    </TestThemeProvider>)
    expect(container.querySelectorAll('.gc-flow-stage')).toHaveLength(1)
    const card = screen.getByText('UI 录制生成').closest('button')!
    fireEvent.click(card)
    expect(onOpenStage).toHaveBeenCalledWith('ui', ui.stages[0], card)
  })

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

  it('仓库画像卡片展示角色与接口双微标，API 分组头徽标直达接口匹配', async () => {
    const onSelectSource = vi.fn()
    const onOpenProfileTab = vi.fn()
    const analysisChain: GenerationChain = {
      kind: 'requirement_analysis', label: '需求分析', configured: true, taskId: 'analysis-task',
      pendingCandidateCount: 0,
      stages: [{ stage: 'extracting_text', label: '材料整理', order: 0, state: 'approved', upstreamStages: [] }],
    }
    const { container } = render(
      <TestThemeProvider>
        <div style={{ width: 1200, height: 700 }}>
          <RequirementGenerationCanvas
            canWrite
            chains={[analysisChain, chain]}
            special={null}
            sourceSelected={null}
            apiMatchChip={{ label: '接口清单 5 · 管理', running: false }}
            profile={{
              statusLabel: '运行中',
              statusClass: 'is-running',
              running: true,
              meta: '3 个仓库',
              roleSummary: '3 仓',
              matchSummary: '5 接口',
              matchRunning: true,
            }}
            onSelectSource={onSelectSource}
            onOpenStage={() => {}}
            onOpenSpecial={() => {}}
            onOpenProfileTab={onOpenProfileTab}
            onInitialize={() => {}}
          />
        </div>
      </TestThemeProvider>,
    )

    await act(async () => {
      const nodes = Array.from(container.querySelectorAll('.react-flow__node'))
      for (const observer of observers) {
        observer(
          nodes.map(target => ({ target, contentRect: { width: 180, height: 100 } } as ResizeObserverEntry)),
          {} as ResizeObserver,
        )
      }
    })

    const user = userEvent.setup()
    const profileCard = await screen.findByRole('button', { name: '仓库画像 · 运行中' })
    expect(profileCard).toHaveClass('is-running')
    expect(profileCard).toHaveAttribute('aria-busy', 'true')

    const roleChip = screen.getByRole('button', { name: '仓库角色 · 3 仓' })
    const matchChip = screen.getByRole('button', { name: '接口匹配 · 5 接口' })
    await user.click(roleChip)
    expect(onOpenProfileTab).toHaveBeenCalledWith('profile', roleChip)
    await user.click(matchChip)
    expect(onOpenProfileTab).toHaveBeenCalledWith('match', matchChip)

    const apiChip = screen.getByRole('button', { name: '管理接口匹配 · 接口清单 5 · 管理' })
    await user.click(apiChip)
    expect(onSelectSource).toHaveBeenCalledWith('api', apiChip)

    // React Flow 省略 sourceHandle/targetHandle 时会取 DOM 中首个对应类型的句柄，主出入口必须保持右出左进。
    const materialNode = container.querySelector('[data-id="requirement_analysis:extracting_text"]')
    expect(materialNode?.querySelector('.react-flow__handle.source')).toHaveClass('react-flow__handle-right')
    expect(materialNode?.querySelector('.react-flow__handle.target')).toHaveClass('react-flow__handle-left')
  })
})

it('性能测试作为独立三阶段分组，单击进入公共阅读区', async () => {
  const open = vi.fn()
  const perf: GenerationChain = { ...chain, kind:'perf', label:'性能测试', stages:[
    { stage:'perf_scenarios', label:'性能场景分析', order:0, state:'not_started', upstreamStages:['extracting_text','interface_config'] },
    { stage:'perf_plans', label:'压测方案设计', order:1, state:'not_started', upstreamStages:['perf_scenarios'] },
    { stage:'perf_cases', label:'性能用例生成', order:2, state:'not_started', upstreamStages:['perf_plans'] },
  ] }
  render(<TestThemeProvider><RequirementGenerationCanvas canWrite chains={[chain, perf]} special={null} sourceSelected={null}
    onSelectSource={() => {}} onOpenStage={open} onOpenSpecial={() => {}} onInitialize={() => {}} /></TestThemeProvider>)
  for (const stage of perf.stages) {
    fireEvent.click(await screen.findByText(stage.label))
    expect(open).toHaveBeenLastCalledWith('perf',stage,expect.any(HTMLElement))
  }
})
