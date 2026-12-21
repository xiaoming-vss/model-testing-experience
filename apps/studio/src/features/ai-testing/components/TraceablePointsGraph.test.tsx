import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'
import { buildTraceablePointsModel } from '../utils/traceablePointsModel'
import { TraceablePointsGraph } from './TraceablePointsGraph'

const content = JSON.stringify({
  artifactType: 'traceable_test_points',
  schemaVersion: '2.0',
  reviewStatus: 'self_review_only',
  testPoints: [{
    id: 'tp-1', entry: '列表', precondition: '已登录', assertions: [{ id: 'tp-1.a1', check: '保存成功', materialBlockIds: ['B1'] }], module: '配置', dimension: '功能场景', title: '【配置】验证保存', basis: 'derived',
    confirmedCriteria: { condition: '名称含一个空格', expectedResult: '提交后保留空格' },
    materialBlockIds: ['B1'], testObjectIds: ['TO1'], impactAreaIds: [], riskIds: [], materialQuestionIds: [], scopeQuestionIds: [],
  }],
  reviewIssues: [],
})

const materialContent = JSON.stringify({
  sources: [{ id: 'S1', name: '需求文档' }],
  materialBlocks: [{ id: 'B1', sourceId: 'S1', kind: 'paragraph', locator: '第一段', content: { text: '保存规则' } }],
})

beforeAll(() => {
  vi.stubGlobal('DOMMatrixReadOnly', class { m22 = 1 })
  vi.stubGlobal('ResizeObserver', class {
    callback: ResizeObserverCallback
    constructor(callback: ResizeObserverCallback) { this.callback = callback }
    observe(target: Element) { queueMicrotask(() => this.callback([{ target, contentRect: { width: 180, height: 100 } } as ResizeObserverEntry], this as unknown as ResizeObserver)) }
    unobserve() {}
    disconnect() {}
  })
})
beforeEach(() => {
  vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockReturnValue(180)
  vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockReturnValue(100)
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue({ x: 0, y: 0, width: 180, height: 100, top: 0, right: 180, bottom: 100, left: 0, toJSON: () => ({}) } as DOMRect)
})
afterAll(() => vi.unstubAllGlobals())
afterEach(() => { cleanup(); vi.restoreAllMocks() })

describe('TraceablePointsGraph', () => {
  it('审查断言展示父测试点、断言数和关联跳转', async () => {
    const reviewIssues = [{ targetType: 'assertion', targetId: 'tp-1.a1', kind: 'unsupported', issue: '缺少依据' }]
    const model = buildTraceablePointsModel(JSON.stringify({ ...JSON.parse(content), reviewIssues }))!
    const find = vi.fn()
    render(<TraceablePointsGraph model={model} mode="issues" selection={{ kind: 'issue', index: 0 }}
      activeIssue={model.issues[0]} expandedSceneIds={new Set()} rootTitle="测试点" onSelect={vi.fn()}
      onSceneSelect={vi.fn()} onFindPoint={find} onEditPoint={vi.fn()} onOpenEvidence={vi.fn()} />)
    expect(await screen.findByText('1 断言')).toBeInTheDocument()
    expect(screen.getByText('断言 · 保存成功')).toBeInTheDocument()
    fireEvent.click(screen.getByText('查看关联测试点'))
    expect(find).toHaveBeenCalledWith('tp-1')
  })

  it('渲染测试点详情卡并可编辑结构化字段，卡片不展示编号', async () => {
    const model = buildTraceablePointsModel(content, materialContent)!
    const onSelect = vi.fn()
    const rename = vi.fn()
    const openEvidence = vi.fn()
    const sceneId = model.modules[0].scenes[0].id
    render(<TraceablePointsGraph
      model={model}
      mode="points"
      selection={{ kind: 'point', id: 'tp-1' }}
      expandedSceneIds={new Set([sceneId])}
      rootTitle="测试点"
      canEditPoints
      onSelect={onSelect}
      onSceneSelect={() => undefined}
      onFindPoint={() => undefined}
      onEditPoint={rename}
      onOpenEvidence={openEvidence}
    />)

    expect(await screen.findByRole('article', { name: '测试点详情' })).toBeInTheDocument()
    fireEvent.keyDown(screen.getByRole('button', { name: '全部测试点，1 个' }), { key: 'Enter' })
    expect(onSelect).toHaveBeenCalledWith({ kind: 'overview' })
    expect(screen.getByText('【配置】验证保存')).toBeInTheDocument()
    expect(screen.queryByText('tp-1')).not.toBeInTheDocument()
    expect(screen.getByText('推断')).toBeInTheDocument()
    expect(screen.getByText('已确认条件')).toBeVisible()
    expect(screen.getByText('名称含一个空格')).toBeVisible()
    expect(screen.getByText('已确认预期')).toBeVisible()
    expect(screen.getByText('提交后保留空格')).toBeVisible()

    fireEvent.click(screen.getByRole('button', { name: '编辑测试点' }))
    const input = screen.getByRole('textbox', { name: '测试点标题' })
    fireEvent.change(input, { target: { value: '【配置】验证更新' } })
    fireEvent.change(screen.getByLabelText('入口'), { target: { value: '详情页' } })
    fireEvent.change(screen.getByLabelText('前置条件'), { target: { value: '已授权' } })
    fireEvent.change(screen.getByLabelText('断言 1'), { target: { value: '更新成功' } })
    fireEvent.click(screen.getByText('添加断言'))
    fireEvent.change(screen.getByLabelText('断言 2'), { target: { value: '刷新列表' } })
    fireEvent.click(screen.getByText('添加断言'))
    fireEvent.click(screen.getAllByText('删除断言')[2])
    fireEvent.click(screen.getAllByRole('checkbox')[1])
    expect(screen.getByText('保存修改').closest('button')).toBeDisabled()
    fireEvent.change(screen.getByLabelText('排除原因 2'), { target: { value: '另行验证' } })
    fireEvent.click(screen.getByText('保存修改'))
    expect(rename).toHaveBeenCalledWith('tp-1', expect.objectContaining({
      title: '【配置】验证更新', entry: '详情页', precondition: '已授权',
      assertions: [{ id: 'tp-1.a1', check: '更新成功', materialBlockIds: ['B1'] },
        { id: 'tp-1.a2', check: '刷新列表', exclusionReason: '另行验证', materialBlockIds: ['B1'] }],
    }))

    fireEvent.click(screen.getByRole('button', { name: /查看 1 块/ }))
    expect(openEvidence).toHaveBeenCalledWith(expect.objectContaining({ title: '【配置】验证保存', blockIds: ['B1'] }))
  })
})
