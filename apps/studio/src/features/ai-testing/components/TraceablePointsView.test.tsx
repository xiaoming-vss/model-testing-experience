import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import JSZip from 'jszip'
import type { ButtonHTMLAttributes, ReactNode } from 'react'
import { saveBlob } from '@/shared/utils/download'
import { notify } from '@/shared/utils/toast'
import type { TraceableGap, TraceableIssue } from '../utils/traceablePointsModel'
import type { TraceableSelection } from '../utils/traceablePointsGraph'

type MockActionProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  action?: string
  size?: string
  icon?: ReactNode
  loading?: boolean
}

const saveImage = vi.fn<() => Promise<void>>()
vi.mock('@/shared/utils/download', () => ({ saveBlob: vi.fn() }))
vi.mock('@/shared/utils/toast', () => ({ notify: { success: vi.fn(), error: vi.fn(), warning: vi.fn() } }))

vi.mock('@/domain/projects/components/ProjectActionButton', async () => {
  const React = await import('react')
  return {
    ProjectActionButton: ({ children, action: _action, size: _size, icon: _icon, loading: _loading, ...props }: MockActionProps) => React.createElement('button', props, children),
  }
})

type MockGraphProps = {
  mode: string
  selection: TraceableSelection
  expandedSceneIds: ReadonlySet<string>
  activeGap?: TraceableGap
  activeIssue?: TraceableIssue
  onSelect: (selection: TraceableSelection) => void
  onSceneSelect: (sceneId: string) => void
  onRenamePoint: (pointId: string, name: string) => void
  onOpenEvidence: (request: { title: string; blockIds: string[] }) => void
}

vi.mock('./TraceablePointsGraph', async () => {
  const React = await import('react')
  const { forwardRef, useImperativeHandle } = React
  return {
    TraceablePointsGraph: forwardRef(function MockTraceablePointsGraph(props: MockGraphProps, ref) {
      useImperativeHandle(ref, () => ({ saveImage, fitView: () => undefined }))
      return React.createElement('div', {
        'data-testid': 'traceable-graph',
        'data-mode': props.mode,
        'data-selection': JSON.stringify(props.selection),
        'data-expanded': [...props.expandedSceneIds].join(','),
        'data-issue': props.activeIssue?.issue ?? '',
        'data-gap': props.activeGap?.id ?? '',
      },
      React.createElement('button', { type: 'button', onClick: () => props.onSelect({ kind: 'point', id: 'P1' }) }, '选择测试点'),
      React.createElement('button', { type: 'button', onClick: () => props.onSelect({ kind: 'module', id: 'module-0' }) }, '选择配置模块'),
      React.createElement('button', { type: 'button', onClick: () => props.onSceneSelect('module-0-scene-0') }, '切换场景'),
      React.createElement('button', { type: 'button', onClick: () => props.onRenamePoint('P1', '【配置】验证更新') }, '重命名测试点'),
      React.createElement('button', { type: 'button', onClick: () => props.onOpenEvidence({ title: '【配置】验证保存', blockIds: ['B1'] }) }, '打开证据'))
    }),
  }
})

import { TraceablePointsView } from './TraceablePointsView'

const content = JSON.stringify({
  artifactType: 'traceable_test_points',
  schemaVersion: '1.0',
  reviewStatus: 'independent_review_failed',
  testPoints: [
    {
      id: 'P1', module: '配置', dimension: '功能场景', name: '【配置】验证保存', basis: 'direct',
      materialBlockIds: ['B1'], testObjectIds: ['TO1'], impactAreaIds: [], riskIds: [], materialQuestionIds: [], scopeQuestionIds: [],
    },
    {
      id: 'P2', module: '配置', dimension: '异常场景', name: '【配置】验证取消', basis: 'derived',
      materialBlockIds: ['B1'], testObjectIds: [], impactAreaIds: [], riskIds: [], materialQuestionIds: [], scopeQuestionIds: [],
    },
  ],
  coverageGaps: [{ id: 'G1', description: '状态待确认', blockedCoverage: '保存后状态', materialBlockIds: [], testObjectIds: ['TO1'], impactAreaIds: [], riskIds: [], materialQuestionIds: [], scopeQuestionIds: [] }],
  reviewIssues: [
    { kind: 'missing', targetType: 'testPoint', targetId: 'P2', issue: '缺少边界说明', suggestion: '补充保存失败的边界', materialBlockIds: [], testObjectIds: [], impactAreaIds: [], riskIds: [], materialQuestionIds: [], scopeQuestionIds: [] },
    { kind: 'granularity', targetType: 'testPoint', targetId: 'P1', issue: '验证保存粒度过粗', suggestion: '拆分为提交、入库和列表刷新', materialBlockIds: [], testObjectIds: [], impactAreaIds: [], riskIds: [], materialQuestionIds: [], scopeQuestionIds: [] },
  ],
})

const materialContent = JSON.stringify({
  sources: [{ id: 'S1', name: '需求文档' }],
  materialBlocks: [{ id: 'B1', sourceId: 'S1', kind: 'paragraph', locator: '第一段', content: { text: '已确认的业务要求' } }],
})

afterEach(() => {
  cleanup()
  vi.resetAllMocks()
})

async function selectExport(name: string) {
  fireEvent.click(screen.getByRole('button', { name: '导出' }))
  fireEvent.click(await screen.findByRole('menuitem', { name }))
}

async function readXMindDownload(callIndex: number, expectedFilename: string) {
  await waitFor(() => expect(saveBlob).toHaveBeenCalledTimes(callIndex + 1))
  const [blob, filename] = vi.mocked(saveBlob).mock.calls[callIndex]
  expect(filename).toBe(expectedFilename)
  const bytes = await new Promise<ArrayBuffer>((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(reader.result as ArrayBuffer)
    reader.onerror = () => reject(reader.error)
    reader.readAsArrayBuffer(blob)
  })
  const zip = await JSZip.loadAsync(bytes, { checkCRC32: true })
  expect(JSON.parse(await zip.file('manifest.json')!.async('string'))['file-entries']).toEqual({
    'content.json': {}, 'metadata.json': {},
  })
  expect(JSON.parse(await zip.file('metadata.json')!.async('string')).dataStructureVersion).toBe('2')
  return JSON.parse(await zip.file('content.json')!.async('string'))[0].rootTopic
}

type XMindTopic = { title: string; children?: { attached: XMindTopic[] } }

function topicTree(topic: XMindTopic): unknown[] {
  return [topic.title, ...(topic.children?.attached.map(topicTree) ?? [])]
}

describe('TraceablePointsView', () => {
  it('三页签共用图谱，工具条展示聚焦卡与审查状态', () => {
    render(<TraceablePointsView content={content} materialContent={materialContent} />)

    const canvas = screen.getByRole('main', { name: '测试点图谱' })
    expect(within(canvas).getByRole('tab', { name: /测试点/ })).toHaveAttribute('aria-selected', 'true')
    expect(within(canvas).getByRole('tab', { name: /审查/ })).toBeInTheDocument()
    expect(screen.getByTestId('traceable-graph')).toHaveAttribute('data-mode', 'points')
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: '测试点图谱' })).not.toBeInTheDocument()
    expect(within(canvas).getByRole('button', { name: '导出' })).toBeInTheDocument()
    expect(screen.queryByRole('complementary', { name: '测试点覆盖索引' })).not.toBeInTheDocument()
    expect(within(canvas).getByRole('button', { name: /全部测试点/ })).toBeInTheDocument()
    expect(screen.getByText('独立审查未通过')).toBeInTheDocument()
    expect(screen.queryByText('P1')).not.toBeInTheDocument()
    expect(screen.queryByText('P2')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('tab', { name: /审查/ }))
    expect(screen.getByTestId('traceable-graph')).toHaveAttribute('data-mode', 'issues')
    expect(screen.getByTestId('traceable-graph')).toHaveAttribute('data-issue', '缺少边界说明')
    const issueTrigger = within(canvas).getByRole('button', { name: /审查问题/ })
    expect(issueTrigger).toHaveAttribute('aria-haspopup', 'menu')
    fireEvent.click(issueTrigger)
    fireEvent.click(screen.getByText('验证保存粒度过粗'))
    expect(screen.getByTestId('traceable-graph')).toHaveAttribute('data-issue', '验证保存粒度过粗')
    expect(within(canvas).getByText(/2\/2/)).toBeInTheDocument()
    expect(screen.queryByText('P2')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('tab', { name: /缺口/ }))
    expect(screen.getByTestId('traceable-graph')).toHaveAttribute('data-mode', 'gaps')
    expect(screen.getByTestId('traceable-graph')).toHaveAttribute('data-gap', 'G1')
    expect(screen.getByText(/G1/)).toBeInTheDocument()
    expect(screen.getByText(/状态待确认/)).toBeInTheDocument()
  })

  it('场景可独立展开，全部展开与收起同步图内分支', () => {
    render(<TraceablePointsView content={content} materialContent={materialContent} />)
    const graph = screen.getByTestId('traceable-graph')
    const sceneButton = screen.getByRole('button', { name: '切换场景' })
    fireEvent.click(sceneButton)
    expect(graph).toHaveAttribute('data-expanded', 'module-0-scene-0')
    fireEvent.click(sceneButton)
    expect(graph).toHaveAttribute('data-expanded', '')

    const expand = screen.getByRole('button', { name: '全部展开' })
    expect(expand).toHaveAttribute('aria-pressed', 'false')
    fireEvent.click(expand)
    expect(graph).toHaveAttribute('data-expanded', 'module-0-scene-0,module-0-scene-1')
    expect(screen.getByRole('button', { name: '收起全部' })).toHaveAttribute('aria-pressed', 'true')
    fireEvent.click(screen.getByRole('button', { name: '收起全部' }))
    expect(graph).toHaveAttribute('data-expanded', '')
    expect(screen.getByRole('button', { name: '适应画布' })).toBeInTheDocument()
  })

  it('选择测试点打开图内详情，材料依据使用弹窗且标题不展示编号', async () => {
    render(<TraceablePointsView content={content} materialContent={materialContent} />)
    fireEvent.click(screen.getByRole('button', { name: '选择测试点' }))
    expect(JSON.parse(screen.getByTestId('traceable-graph').getAttribute('data-selection')!)).toMatchObject({ kind: 'point', id: 'P1' })
    expect(screen.getAllByText('【配置】验证保存').length).toBeGreaterThan(0)
    expect(screen.queryByText('P1')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: '打开证据' }))
    expect(await screen.findByText('已确认的业务要求')).toBeInTheDocument()
    expect(screen.getAllByText('【配置】验证保存').length).toBeGreaterThan(0)
    expect(screen.queryByText('P1')).not.toBeInTheDocument()
  })

  it('重命名保留引用并把审查状态重置为自审', async () => {
    const change = vi.fn()
    render(<TraceablePointsView content={content} materialContent={materialContent} onChange={change} />)
    fireEvent.click(screen.getByRole('button', { name: '重命名测试点' }))
    await waitFor(() => expect(change).toHaveBeenCalled())
    const output = JSON.parse(change.mock.calls[0][0])
    expect(output.reviewStatus).toBe('self_review_only')
    expect(output.testPoints[0]).toMatchObject({ name: '【配置】验证更新', materialBlockIds: ['B1'] })
  })

  it('无效产物显示空状态', () => {
    render(<TraceablePointsView content="{}" />)
    expect(screen.getByText('测试点格式无效，请重新生成')).toBeInTheDocument()
  })

  it('从导出菜单保存当前图谱 PNG', async () => {
    saveImage.mockResolvedValue(undefined)
    render(<TraceablePointsView content={content} />)
    fireEvent.click(screen.getByRole('button', { name: '全部展开' }))
    await selectExport('保存图片（.png）')
    expect(saveImage).toHaveBeenCalledOnce()
    await waitFor(() => expect(notify.success).toHaveBeenCalledWith('图片已保存'))
    expect(saveBlob).not.toHaveBeenCalled()
  })

  it('场景折叠并聚焦模块时导出完整 XMind，切换版本后读取新树', async () => {
    const requirementName = '设备发现 / 绑定'
    const filename = '设备发现 绑定-测试点.xmind'
    const longTitle = '验证绑定后完整保留设备序列号、中文名称、特殊符号与全部参数。'.repeat(5)
    const artifact = JSON.parse(content)
    artifact.testPoints.push(
      { id: 'P3', module: '发现', dimension: '功能场景', name: '发现在线设备' },
      { id: 'P4', module: '配置', dimension: '功能场景', name: longTitle },
    )
    const { rerender } = render(<TraceablePointsView content={JSON.stringify(artifact)} requirementName={requirementName} />)
    fireEvent.click(screen.getByRole('button', { name: '选择配置模块' }))
    expect(screen.getByTestId('traceable-graph')).toHaveAttribute('data-expanded', '')
    expect(screen.getByTestId('traceable-graph')).toHaveAttribute('data-selection', '{"kind":"module","id":"module-0"}')
    await selectExport('XMind（.xmind）')
    expect(topicTree(await readXMindDownload(0, filename))).toEqual([
      requirementName,
      ['配置', ['功能场景', ['【配置】验证保存'], [longTitle]], ['异常场景', ['【配置】验证取消']]],
      ['发现', ['功能场景', ['发现在线设备']]],
    ])
    expect(saveImage).not.toHaveBeenCalled()

    const candidate = { ...artifact, testPoints: [{ module: '绑定', dimension: '恢复', name: '候选版重新绑定' }] }
    rerender(<TraceablePointsView content={JSON.stringify(candidate)} requirementName={requirementName} />)
    await selectExport('XMind（.xmind）')
    expect(topicTree(await readXMindDownload(1, filename))).toEqual([
      requirementName, ['绑定', ['恢复', ['候选版重新绑定']]],
    ])
  })

  it('没有测试点时提示原因，下载失败时提示重试', async () => {
    const empty = JSON.stringify({ artifactType: 'traceable_test_points', testPoints: [] })
    const { rerender } = render(<TraceablePointsView content={empty} />)
    await selectExport('XMind（.xmind）')
    expect(notify.warning).toHaveBeenCalledWith('当前版本没有测试点可导出')
    expect(saveBlob).not.toHaveBeenCalled()

    rerender(<TraceablePointsView content={content} />)
    vi.mocked(saveBlob).mockImplementationOnce(() => { throw new Error('download failed') })
    await selectExport('XMind（.xmind）')
    await waitFor(() => expect(notify.error).toHaveBeenCalledWith('XMind 导出失败，请重试'))
    expect(screen.getByRole('button', { name: '导出' })).toBeEnabled()
  })
})

it('删除测试点前预览影响并保留共享判据和无关意见', async () => {
  const change = vi.fn()
  const data = { ...JSON.parse(content), acceptanceCriteria: [{ id: 'G1', expected: '保存成功', pointIds: ['P1'] }, { id: 'G2', expected: '共享', pointIds: ['P1', 'P2'] }] }
  render(<TraceablePointsView content={JSON.stringify(data)} onChange={change} />)
  fireEvent.click(screen.getByText('选择测试点'))
  fireEvent.click(screen.getByText('删除测试点'))
  expect(await screen.findByText(/G1.*将标记为已排除/)).toBeInTheDocument()
  expect(screen.getByText(/G2.*仅解除当前关联/)).toBeInTheDocument()
  expect(change).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', { name: '确认删除' }))
  await waitFor(() => expect(change).toHaveBeenCalled())
  const next = JSON.parse(change.mock.calls[0][0])
  expect(next.testPoints).toEqual([data.testPoints[1]])
  expect(next.reviewIssues).toEqual([data.reviewIssues[0]])
  expect(next.acceptanceCriteria).toMatchObject([{ pointIds: [], exclusionReason: '人工删除测试点 P1' }, { pointIds: ['P2'], needsReview: true }])
})
