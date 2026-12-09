import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { TestThemeProvider } from '@/test/TestThemeProvider'
import type { DependencyGraph } from '../api/apiDependency.contract'
import type { InterfaceConfigItem } from '../api/interfaceConfig.api'
import { ApiDependencyWorkspace } from './ApiDependencyWorkspace'

vi.mock('./ApiInterfaceSelector', () => ({
  ApiInterfaceSelector: ({ onSelectionRows, autoFocus }: {
    onSelectionRows?: (rows: object[]) => void
    autoFocus: boolean
  }) => <button autoFocus={autoFocus} onClick={() => onSelectionRows?.([{
    interfaceId: 'c', name: '订单明细', method: 'GET', path: '/orders/b',
    softwareRepositoryId: 'repo', softwareRepositoryName: '订单服务', description: '', tags: [], requirements: [], sourceType: 'manual',
  }])}>选择订单明细</button>,
}))

class ResizeObserverMock {
  private readonly callback: ResizeObserverCallback
  constructor(callback: ResizeObserverCallback) { this.callback = callback }
  observe(target: Element) {
    this.callback([{
      target,
      contentRect: { width: 800, height: 600, top: 0, left: 0, bottom: 600, right: 800, x: 0, y: 0, toJSON: () => ({}) },
    } as unknown as ResizeObserverEntry], this as unknown as ResizeObserver)
  }
  unobserve() {}
  disconnect() {}
}

const items: InterfaceConfigItem[] = [
  { interfaceId: 'a', name: '获取任务详情', method: 'GET', path: '/tasks/{id}', source: 'automatic', availability: 'available' },
  { interfaceId: 'b', name: '更新任务并保留作业', method: 'PUT', path: '/tasks/{id}/keep-jobs', source: 'automatic', availability: 'available' },
  { interfaceId: 'c', name: '订单明细', method: 'GET', path: '/orders/b', source: 'manual', availability: 'available' },
]

const graph: DependencyGraph = {
  schemaVersion: 'api_dependency_graph/1.0',
  scenarios: [{
    scenarioId: 'scene', title: '场景', targetStepId: 'b',
    steps: [
      { stepId: 'a', interfaceId: 'a', source: 'manual', evidenceRefs: [] },
      { stepId: 'b', interfaceId: 'b', source: 'manual', evidenceRefs: [] },
    ],
    dependencies: [], inputs: [],
  }],
}

const editor = { conflict: false, start: vi.fn(), markDirty: vi.fn(), clear: vi.fn() }

beforeEach(() => {
  vi.stubGlobal('ResizeObserver', ResizeObserverMock)
  vi.stubGlobal('DOMMatrixReadOnly', class { m22 = 1 })
})
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); vi.clearAllMocks() })

it('renders the real canvas, adds a step, selects a node and connects ports', async () => {
  const onChange = vi.fn()
  render(<TestThemeProvider><ApiDependencyWorkspace requirementId="req" projectId="project" items={items}
    graph={graph} currentSource={false} canImport editable canRemove onRemoveInterface={() => undefined}
    dirty={false} stale={false} busy={false} blocked={false} fieldDirty={false} editor={editor}
    leaveFields={() => true} onDiscardFields={() => undefined} onChange={onChange}
    /></TestThemeProvider>)
  expect(await screen.findByText('获取任务详情')).toBeInTheDocument()
  expect(screen.getByText('更新任务并保留作业')).toBeInTheDocument()
  expect(screen.getByText('场景目标')).toBeInTheDocument()

  fireEvent.click(screen.getByText('获取任务详情'))
  expect(await screen.findByRole('button', { name: '移除步骤' })).toBeInTheDocument()

  fireEvent.click(screen.getByText('添加接口'))
  expect(await screen.findByText('从接口库添加步骤')).toBeInTheDocument()
  fireEvent.click(screen.getByText('选择订单明细'))
  fireEvent.click(screen.getByText('添加到画布'))
  await waitFor(() => expect(onChange).toHaveBeenCalledWith(expect.objectContaining({
    scenarios: [expect.objectContaining({ steps: expect.arrayContaining([expect.objectContaining({ interfaceId: 'c' })]) })],
  })))

  fireEvent.click(document.querySelector('[aria-label="获取任务详情 · 输出连接点"]')!)
  fireEvent.click(document.querySelector('[aria-label="更新任务并保留作业 · 输入连接点"]')!)
  await waitFor(() => expect(onChange).toHaveBeenCalledWith(expect.objectContaining({
    scenarios: [expect.objectContaining({ dependencies: [expect.objectContaining({ fromStepId: 'a', toStepId: 'b' })] })],
  })))
})

it('switches scenes and filters the resource pool before staging an interface', async () => {
  const onChange = vi.fn()
  const next = { ...graph.scenarios[0], scenarioId: 'next', title: 'DFMR 三阶段下发、心跳与完成', steps: [], targetStepId: null }
  render(<TestThemeProvider><ApiDependencyWorkspace requirementId="req" projectId="project" items={items}
    graph={{ ...graph, scenarios: [...graph.scenarios, next] }} currentSource={false} canImport editable canRemove onRemoveInterface={vi.fn()}
    dirty={false} stale={false} busy={false} blocked={false} fieldDirty={false} editor={editor}
    leaveFields={() => true} onDiscardFields={vi.fn()} onChange={onChange} /></TestThemeProvider>)
  expect(screen.queryByRole('complementary', { name: '关系配置' })).not.toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: /DFMR 三阶段下发、心跳与完成.*0 步骤.*0 连线.*空场景/ }))
  const pool = screen.getByRole('region', { name: '接口资源池' })
  fireEvent.change(within(pool).getByRole('searchbox', { name: '搜索接口' }), { target: { value: '/orders/b' } })
  expect(within(pool).queryByText('获取任务详情')).not.toBeInTheDocument()
  fireEvent.click(within(pool).getByRole('button', { name: '加入当前场景 订单明细' }))
  expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ scenarios: [graph.scenarios[0],
    expect.objectContaining({ scenarioId: 'next', steps: [expect.objectContaining({ interfaceId: 'c', source: 'manual' })] })] }))
})

it('fits the measured target instead of the whole graph after changing scenes', async () => {
  vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockImplementation(function (this: HTMLElement) {
    return this.classList.contains('react-flow__node') ? 222 : 800
  })
  vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockImplementation(function (this: HTMLElement) {
    return this.classList.contains('react-flow__node') ? 112 : 600
  })
  const [original] = graph.scenarios
  const other = { ...original, scenarioId: 'other', title: '跨场景定位', steps: [
    { ...original.steps[0], stepId: 'far', position: { x: 0, y: 0 } },
    { ...original.steps[1], stepId: 'precise', position: { x: 3200, y: 800 } },
  ] }
  const props = { requirementId: 'req', projectId: 'project', items, graph: { ...graph, scenarios: [original, other] },
    currentSource: false, canImport: true, editable: true, canRemove: true, onRemoveInterface: vi.fn(), dirty: false, stale: false,
    busy: false, blocked: false, fieldDirty: false, editor, leaveFields: () => true, onDiscardFields: vi.fn(), onChange: vi.fn() }
  const view = render(<TestThemeProvider><ApiDependencyWorkspace {...props} /></TestThemeProvider>)
  await screen.findByRole('group', { name: '获取任务详情' })
  view.rerender(<TestThemeProvider><ApiDependencyWorkspace {...props}
    focus={{ scenarioId: 'other', selection: { type: 'step', id: 'precise' }, nonce: 'locate-other' }} /></TestThemeProvider>)
  await waitFor(() => expect(document.activeElement).toHaveAttribute('data-id', 'precise'))
  const canvas = document.querySelector('[aria-label="依赖画布"]') as HTMLElement
  const viewport = canvas.querySelector<HTMLElement>('.react-flow__viewport')!
  const values = viewport.style.transform.match(/-?\d+(?:\.\d+)?/g)!.map(Number)
  const [x, y, zoom] = values
  expect(canvas.offsetWidth).toBe(800)
  expect(canvas.offsetHeight).toBe(600)
  expect(zoom).toBeGreaterThan(0.8)
  expect(x + 3200 * zoom).toBeGreaterThanOrEqual(0)
  expect(x + 3422 * zoom).toBeLessThanOrEqual(canvas.offsetWidth * 0.54)
  expect(y + 800 * zoom).toBeGreaterThanOrEqual(0)
  expect(y + 912 * zoom).toBeLessThanOrEqual(canvas.offsetHeight)
})
