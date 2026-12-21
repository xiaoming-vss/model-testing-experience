import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { useState, type ButtonHTMLAttributes, type ReactNode } from 'react'
import type { GeneratedCasesSelection } from '../utils/generatedCasesGraph'
import type { GeneratedCaseEntry, GeneratedCasesModel } from '../utils/generatedCasesModel'

vi.mock('@/domain/projects/components/ProjectActionButton', async () => {
  const React = await import('react')
  return {
    ProjectActionButton: ({ children, action: _action, size: _size, icon: _icon, loading: _loading, ...props }: ButtonHTMLAttributes<HTMLButtonElement> & { action?: string; size?: string; icon?: ReactNode; loading?: boolean }) => React.createElement('button', props, children),
  }
})

type MockGraphProps = {
  model: GeneratedCasesModel
  selection: GeneratedCasesSelection
  expandedSceneIds: ReadonlySet<string>
  canDelete: boolean
  onChangeCase?: (entry: GeneratedCaseEntry, patch: Record<string, unknown>) => void
  onDeleteCase?: (entry: GeneratedCaseEntry) => void
  onSelect: (selection: GeneratedCasesSelection) => void
  onSceneSelect: (sceneId: string) => void
}

vi.mock('./GeneratedCasesGraph', async () => {
  const React = await import('react')
  const { forwardRef, useImperativeHandle } = React
  const button = (label: string, onClick: () => void, key?: string) => React.createElement('button', { type: 'button', onClick, key }, label)
  return {
    GeneratedCasesGraph: forwardRef(function MockGeneratedCasesGraph(props: MockGraphProps, ref) {
      useImperativeHandle(ref, () => ({ saveImage: async () => undefined, fitView: () => undefined }))
      const entries = props.model.entries
      return React.createElement('div', {
        'data-testid': 'generated-cases-graph',
        'data-selection': JSON.stringify(props.selection),
        'data-expanded': [...props.expandedSceneIds].join(','),
      },
      button('选择第一', () => props.onSelect({ kind: 'case', key: entries[0].key }), 'first'),
      button('选择第三', () => props.onSelect({ kind: 'case', key: entries[2].key }), 'third'),
      button('切换首个类型', () => props.onSceneSelect(props.model.modules[0].scenes[0].id), 'scene'),
      button('编辑第一', () => props.onChangeCase?.(entries[0], { case_title: '新名称' }), 'edit'),
      props.canDelete ? button('删除第一', () => props.onDeleteCase?.(entries[0]), 'delete') : null,
      )
    }),
  }
})

import { GeneratedCasesReviewView } from './GeneratedCasesReviewView'

const content = JSON.stringify({
  cases: [
    { case_id: 'case-a', case_module: '模块A', case_type: '功能测试', case_title: '用例甲', priority: 'P1' },
    { case_id: 'case-b', case_module: '模块A', case_type: '功能测试', case_title: '用例乙', priority: 'P2' },
    { case_id: 'case-c', case_module: '模块B', case_type: '异常测试', case_title: '用例丙', priority: 'P3' },
  ],
})

function Draft({ allowDelete = false }: { allowDelete?: boolean }) {
  const [value, setValue] = useState(content)
  return <>
    <output data-testid="draft">{value}</output>
    <GeneratedCasesReviewView allowDelete={allowDelete} content={value} onChange={setValue} />
  </>
}

function selectionOf() {
  return JSON.parse(screen.getByTestId('generated-cases-graph').getAttribute('data-selection')!) as GeneratedCasesSelection
}

afterEach(cleanup)

describe('GeneratedCasesReviewView', () => {
  it('零条新用例时仍展示历史用例及其三类结论', () => {
    render(<GeneratedCasesReviewView content={JSON.stringify({
      cases: [],
      historicalCaseFindings: [
        { caseId: 'case-a', decision: 'reuse', title: '旧用例甲', pointRefs: [{ pointId: 'tp-1' }] },
        { caseId: 'case-b', decision: 'modify', title: '旧用例乙', modificationHint: '调整数量上限' },
        { caseId: 'case-c', decision: 'invalidate', title: '旧用例丙', reason: '旧规则已取消' },
      ],
    })} />)
    expect(screen.getByText('本轮没有新生成的用例')).toBeInTheDocument()
    const history = screen.getByRole('region', { name: '历史用例结论' })
    expect(within(history).getByText('可复用')).toBeInTheDocument()
    expect(within(history).getByText('需修改')).toBeInTheDocument()
    expect(within(history).getByText('建议失效')).toBeInTheDocument()
    expect(within(history).getByText('关联测试点 tp-1')).toBeInTheDocument()
    expect(within(history).getByText('调整数量上限')).toBeInTheDocument()
  })

  it('历史核验结论通过工具条弹窗查看', async () => {
    render(<GeneratedCasesReviewView content={JSON.stringify({
      cases: JSON.parse(content).cases,
      historicalCaseFindings: [
        { caseId: 'case-a', decision: 'reuse', title: '旧用例甲', pointRefs: [{ pointId: 'tp-1' }] },
        { caseId: 'case-b', decision: 'modify', title: '旧用例乙', modificationHint: '调整数量上限' },
        { caseId: 'case-c', decision: 'invalidate', title: '旧用例丙', reason: '旧规则已取消' },
      ],
    })} />)
    expect(screen.queryByRole('dialog', { name: /历史用例结论/ })).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /历史核验/ }))
    const dialog = await screen.findByRole('dialog', { name: /历史用例结论/ })
    expect(within(dialog).getByText('可复用')).toBeInTheDocument()
    expect(within(dialog).getByText('需修改')).toBeInTheDocument()
    expect(within(dialog).getByText('建议失效')).toBeInTheDocument()
    expect(within(dialog).getByText('调整数量上限')).toBeInTheDocument()
  })

  it('渲染画布与工具条，不显示用例索引和右侧详情栏', async () => {
    render(<GeneratedCasesReviewView content={content} />)
    expect(screen.getByRole('heading', { name: '完整用例图谱' })).toHaveClass('sr-only')
    expect(screen.queryByRole('complementary', { name: '用例索引' })).not.toBeInTheDocument()
    expect(screen.getByText('只读产物')).toBeInTheDocument()
    expect(screen.queryByRole('textbox', { name: '搜索用例、模块或类型' })).not.toBeInTheDocument()
    const canvas = screen.getByRole('main', { name: '完整用例图谱' })
    expect(within(canvas).getByRole('button', { name: /全部用例/ })).toBeInTheDocument()
    expect(within(canvas).getByRole('button', { name: '全部展开' })).toBeInTheDocument()
    expect(within(canvas).getByRole('button', { name: '适应画布' })).toBeInTheDocument()
    expect(within(canvas).getByRole('button', { name: '保存图谱' })).toBeInTheDocument()
    expect(screen.queryByRole('complementary', { name: '选中用例详情' })).not.toBeInTheDocument()
    await waitFor(() => expect(selectionOf()).toEqual({ kind: 'overview' }))
    expect(screen.getByTestId('generated-cases-graph').getAttribute('data-expanded')).toBe('')

    fireEvent.click(screen.getByRole('button', { name: '选择第一' }))
    await waitFor(() => expect(selectionOf()).toMatchObject({ kind: 'case', key: '模块A:0' }))
    expect(screen.getByTestId('generated-cases-graph').getAttribute('data-expanded')).toContain('module-0-scene-0')
  })

  it('用例类型可独立展开，全部展开与收起同步图内分支', async () => {
    render(<GeneratedCasesReviewView content={content} />)
    const graph = screen.getByTestId('generated-cases-graph')
    expect(graph.getAttribute('data-expanded')).toBe('')
    fireEvent.click(screen.getByRole('button', { name: '切换首个类型' }))
    expect(graph.getAttribute('data-expanded')).toContain('module-0-scene-0')
    fireEvent.click(screen.getByRole('button', { name: '切换首个类型' }))
    expect(graph.getAttribute('data-expanded')).not.toContain('module-0-scene-0')

    fireEvent.click(screen.getByRole('button', { name: '全部展开' }))
    expect(graph.getAttribute('data-expanded')).toContain('module-0-scene-0,module-1-scene-0')
    expect(screen.getByRole('button', { name: '收起全部' })).toHaveAttribute('aria-pressed', 'true')
    fireEvent.click(screen.getByRole('button', { name: '收起全部' }))
    expect(graph.getAttribute('data-expanded')).toBe('')
  })

  it('编辑用例名称更新内容并保留其他字段', async () => {
    const change = vi.fn()
    const data = JSON.parse(content)
    data.cases[0].sourcePoints = [{ stage: 'case_names', pointId: 'tp-1' }]
    data.assertionEvidence = [{ assertionId: 'tp-1.a1', pointId: 'tp-1', evidence: [{ caseId: 'case-a', step: 1 }] }]
    render(<GeneratedCasesReviewView content={JSON.stringify(data)} onChange={change} />)
    fireEvent.click(screen.getByRole('button', { name: '编辑第一' }))
    const output = JSON.parse(change.mock.calls[0][0])
    expect(output.cases[0].sourcePoints).toEqual(data.cases[0].sourcePoints)
    expect(output.assertionEvidence).toEqual(data.assertionEvidence)
    expect(output.cases[0]).toMatchObject({ case_title: '新名称', case_id: 'case-a', case_type: '功能测试' })
  })

  it('删除当前用例后顺延选中下一条', async () => {
    render(<Draft allowDelete />)
    fireEvent.click(await screen.findByRole('button', { name: '删除第一' }))
    fireEvent.click(await screen.findByRole('button', { name: '确认删除' }))
    await waitFor(() => {
      const cases = JSON.parse(screen.getByTestId('draft').textContent!).cases as Array<{ case_title: string }>
      expect(cases.map(item => item.case_title)).toEqual(['用例乙', '用例丙'])
    })
    await waitFor(() => expect(selectionOf()).toMatchObject({ kind: 'case', key: '模块A:0' }))
  })

  it('删除当前选中项之前的用例后保持原选中项', async () => {
    render(<Draft allowDelete />)
    fireEvent.click(screen.getByRole('button', { name: '选择第三' }))
    await waitFor(() => expect(selectionOf()).toMatchObject({ kind: 'case', key: '模块B:2' }))
    fireEvent.click(screen.getByRole('button', { name: '删除第一' }))
    fireEvent.click(await screen.findByRole('button', { name: '确认删除' }))
    await waitFor(() => {
      const cases = JSON.parse(screen.getByTestId('draft').textContent!).cases as Array<{ case_title: string }>
      expect(cases.map(item => item.case_title)).toEqual(['用例乙', '用例丙'])
    })
    await waitFor(() => expect(selectionOf()).toMatchObject({ kind: 'case', key: '模块B:1' }))
  })

  it('只读模式不展示删除操作', async () => {
    render(<GeneratedCasesReviewView content={content} />)
    await waitFor(() => expect(selectionOf()).toEqual({ kind: 'overview' }))
    expect(screen.queryByRole('button', { name: '删除第一' })).not.toBeInTheDocument()
  })

  it('无效产物显示空态', () => {
    render(<GeneratedCasesReviewView content="not-json" />)
    expect(screen.getByText('用例格式无效，请重新生成')).toBeInTheDocument()
  })
})

const original = {
  caseId: 'C1', suiteId: 'S1', title: '旧的校验', module: '登录', preconditions: [],
  steps: [{ position: 1, action: '提交', expected: '无需验证码' }],
}
const draft = { caseId: 'C1', title: '新的校验', module: '登录', preconditions: [], steps: [{ action: '提交', expected: '验证成功' }] }
const mixed = JSON.stringify({
  cases: [{ case_title: '找回密码', case_module: '登录' }],
  historicalCaseFindings: [
    { caseId: 'C1', decision: 'modify', original, draft, reason: '校验方式调整', pointRefs: [{ pointId: 'tp-1' }] },
    { caseId: 'C2', decision: 'invalidate', original: { ...original, caseId: 'C2' } },
    { caseId: 'C3', decision: 'reuse', original: { ...original, caseId: 'C3' } },
  ],
})

it('四类变更分别筛选，审核目标只包含当前筛选内的待审项', async () => {
  const onReview = vi.fn()
  render(<GeneratedCasesReviewView content={mixed} review={{ 'history:C2': 'reject' }} onReview={onReview} />)
  expect(screen.getByText('全部 4')).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: /确\s*认$/ }))
  expect(onReview).toHaveBeenCalledWith(['new:0', 'history:C1', 'history:C3'], 'confirm')
  fireEvent.click(screen.getByText('修改 1'))
  fireEvent.click(screen.getByRole('button', { name: '选择第一' }))
  const dialog = within(await screen.findByRole('dialog'))
  expect(dialog.getByText('无需验证码')).toBeInTheDocument()
  expect(dialog.getByText('验证成功')).toBeInTheDocument()
  fireEvent.click(dialog.getByRole('button', { name: /拒\s*绝/ }))
  expect(onReview).toHaveBeenLastCalledWith(['history:C1'], 'reject')
})

it('完整用例中编辑历史草稿不覆盖原文或混入新增数组', async () => {
  const onChange = vi.fn()
  render(<GeneratedCasesReviewView content={mixed} onChange={onChange} />)
  fireEvent.click(screen.getByText('修改 1'))
  fireEvent.click(screen.getByRole('button', { name: '选择第一' }))
  fireEvent.change(await screen.findByLabelText('步骤 1 · 预期'), { target: { value: '新预期' } })
  const value = JSON.parse(onChange.mock.calls[0][0])
  expect(value.cases).toEqual(JSON.parse(mixed).cases)
  expect(value.historicalCaseFindings[0].original).toEqual(original)
  expect(value.historicalCaseFindings[0].draft.steps[0].expected).toBe('新预期')
})

it('待确认的失效项从批量审核中隔离，复核入口展示冲突原因和补充证据', async () => {
  const onReview = vi.fn()
  const data = JSON.parse(mixed)
  Object.assign(data.historicalCaseFindings[1], { decision: 'needs_confirmation', retentionReview: { hold: true, reason: '版本检查仍然需要' } })
  data.coverageChecks = [{ status: 'added', target: '超时拦截', resolution: '已补充可执行步骤', blockId: 'b-1' }]
  render(<GeneratedCasesReviewView content={JSON.stringify(data)} review={{}} onReview={onReview} />)
  expect(screen.getByText('全部 3')).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: /确\s*认$/ }))
  expect(onReview).toHaveBeenCalledWith(['new:0', 'history:C1', 'history:C3'], 'confirm')
  fireEvent.click(screen.getByText('覆盖复核 2 · 待核实 1'))
  const dialog = within(await screen.findByRole('dialog'))
  expect(dialog.getByText('版本检查仍然需要')).toBeInTheDocument()
  expect(dialog.getByText('已补充可执行步骤')).toBeInTheDocument()
})

it('明确区分当前需求正式库与外部历史用例', async () => {
  const data = JSON.parse(mixed)
  data.historicalCaseFindings[2].origin = 'current'
  render(<GeneratedCasesReviewView content={JSON.stringify(data)} />)
  fireEvent.click(screen.getByText('复用 1'))
  fireEvent.click(screen.getByRole('button', { name: '选择第一' }))
  expect(within(await screen.findByRole('dialog')).getByText(/本需求正式库/)).toBeInTheDocument()
})

it('联合覆盖展示分支步骤，拒绝成员后提示补测，待确认内容单独提示', async () => {
  const data = JSON.parse(mixed)
  data.jointChecks = [{ target: '禁止非失败重试', execution: '回查下发记录', members: [
    { caseId: 'C1', branch: '等待', steps: [1, 2] }, { caseId: 'C3', branch: '执行中', steps: [1] },
  ] }]
  data.pendingConfirmations = [{ blockId: 'b1', items: ['文案待定'] }]
  data.assertionEvidence = [{ assertionId: 'tp-1.a1', pointId: 'tp-1', status: 'needs_review', check: '停留原阶段', evidence: [{ caseId: 'C1', step: 2 }] }]
  render(<GeneratedCasesReviewView content={JSON.stringify(data)} review={{ 'history:C1': 'reject' }} />)
  fireEvent.click(screen.getByText('覆盖复核 3 · 待核实 3'))
  const modal = within(await screen.findByRole('dialog'))
  expect(modal.getByText('联合覆盖待补测')).toBeInTheDocument()
  expect(modal.getByText(/已拒绝.*步骤 1、2.*等待.*执行中/)).toBeInTheDocument()
  expect(modal.getByText('文案待定')).toBeInTheDocument()
  expect(modal.getByText(/tp-1.a1 · 停留原阶段/)).toBeInTheDocument()
})

it('删除预览列出断言和意见，清理独占与共享证据', async () => {
  const change = vi.fn()
  const data = JSON.parse(content)
  data.reviewIssues = [{ caseIds: ['case-a'], issue: '无需保留' }, { caseIds: ['case-b'], issue: '保留' }]
  data.assertionEvidence = [{ assertionId: 'tp-1.a1', pointId: 'tp-1', check: '保存成功', status: 'mapped', evidence: [{ caseId: 'case-a' }] },
    { assertionId: 'tp-1.a2', pointId: 'tp-1', check: '返回', status: 'mapped', evidence: [{ caseId: 'case-a' }, { caseId: 'case-b' }] }]
  render(<GeneratedCasesReviewView content={JSON.stringify(data)} onChange={change} allowDelete />)
  fireEvent.click(screen.getByText('删除第一'))
  expect(await screen.findByText(/移除审核意见.*无需保留/)).toBeInTheDocument()
  expect(screen.getByText(/tp-1.a1.*已排除/)).toBeInTheDocument()
  expect(screen.getByText(/tp-1.a2.*仅移除/)).toBeInTheDocument()
  expect(change).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', { name: '确认删除' }))
  await waitFor(() => expect(change).toHaveBeenCalled())
  const next = JSON.parse(change.mock.calls[0][0])
  expect(next.reviewIssues).toEqual([data.reviewIssues[1]])
  expect(next.assertionEvidence).toMatchObject([{ status: 'excluded', evidence: [], exclusionReason: '人工删除用例 case-a' },
    { status: 'mapped', evidence: [{ caseId: 'case-b' }] }])
})

it('覆盖复核列出待确认测试点及五种断言状态', async () => {
  const data = JSON.parse(content)
  data.pendingTestPoints = [{ pointId: 'tp-2', title: '验证重试', assertionIds: ['tp-2.a1'], reason: '次数待定' }]
  data.assertionEvidence = ['mapped', 'historical', 'excluded', 'pending', 'needs_review'].map((status, i) => ({
    assertionId: `tp-1.a${i + 1}`, pointId: 'tp-1', check: `校验 ${i + 1}`, status, evidence: [],
    ...(status === 'historical' && { historicalCaseId: '旧用例编号' }),
    ...(status === 'excluded' && { exclusionReason: '超出本次范围' }),
  }))
  render(<GeneratedCasesReviewView content={JSON.stringify(data)} />)
  fireEvent.click(screen.getByText('覆盖复核 6 · 待核实 3'))
  const modal = within(await screen.findByRole('dialog'))
  for (const label of ['已绑定', '历史复用', '已排除', '待确认', '待复核']) expect(modal.getByText(label)).toBeInTheDocument()
  expect(modal.getByText(/tp-2 · 验证重试/)).toBeInTheDocument()
  expect(modal.getByText(/未计入覆盖 · tp-2.a1/)).toBeInTheDocument()
  expect(modal.getByText(/旧用例编号/)).toBeInTheDocument()
  expect(modal.getByText(/超出本次范围/)).toBeInTheDocument()
})
