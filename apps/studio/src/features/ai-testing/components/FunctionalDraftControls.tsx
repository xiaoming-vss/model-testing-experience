import { useRemovalPreview } from '../hooks/useRemovalPreview'
import { randomId } from '@/shared/utils/crypto'
import { Button, Input, Select } from 'antd'
import { changePoint, pointGoals, readCases, rebindStep, stepIds, type CaseDraft } from '../utils/functionalDraft'

export function PointCriteria({ artifact, selected, onChange }: {
  artifact: Record<string, unknown>; selected?: string; onChange?: (value: string) => void
}) {
  const { confirmRemoval, dialog } = useRemovalPreview()
  const goals = pointGoals(artifact)
  const notes = goals.filter(g => g.needsReview || g.exclusionReason)
  const remove = () => {
    if (!selected || !onChange) return
    const impact = goals.filter(g => g.pointIds.includes(selected)).map(g =>
      `${g.id} · ${g.expected} · ${g.pointIds.length > 1 ? '仅解除当前关联' : '将标记为已排除'}`)
    confirmRemoval(`删除测试点 ${selected}？`, impact, () => onChange(changePoint(artifact, selected)))
  }
  if (!notes.length && !(selected && onChange)) return null
  return <div className="flex max-h-32 items-start gap-3 overflow-y-auto border-b border-app-surface-border px-3 py-2 text-xs">
    {dialog}
    {selected && onChange && <Button danger size="small" onClick={remove}
      disabled={!goals.length && Array.isArray(artifact.testPoints) && artifact.testPoints.length === 1}>删除测试点</Button>}
    <div>{notes.map(g => <div key={g.id}>{g.id} · {g.expected} · {g.exclusionReason ? `已排除 · ${g.exclusionReason}` : `待复核 · ${g.reviewReason ?? '请确认覆盖语义'}`}</div>)}</div>
  </div>
}

export function StepEditor({ row, onChange }: { row: CaseDraft; onChange: (patch: Record<string, unknown>) => void }) {
  const steps = stepIds(row).map((id, i) => ({ id, action: row.test_steps[i], expected: row.expected_results[i] ?? '' }))
  function save() {
    onChange({ stepIds: steps.map(s => s.id), test_steps: steps.map(s => s.action), expected_results: steps.map(s => s.expected) })
  }
  function insert(i: number) {
    steps.splice(i, 0, { id: randomId(), action: '', expected: '' })
    save()
  }
  function move(i: number, to: number) {
    steps.splice(to, 0, ...steps.splice(i, 1))
    save()
  }
  return <div className="grid min-w-0 gap-3 py-1">
    {steps.map((step, i) => <div key={step.id} className="grid gap-1.5">
      <div className="flex flex-wrap items-center gap-1 text-xs">
        <strong>步骤 {i + 1}</strong>
        <Button size="small" autoInsertSpace={false} onClick={() => insert(i)}>前插</Button>
        <Button size="small" autoInsertSpace={false} disabled={!i} onClick={() => move(i, i - 1)}>上移</Button>
        <Button size="small" autoInsertSpace={false} disabled={i === steps.length - 1} onClick={() => move(i, i + 1)}>下移</Button>
        <Button size="small" danger disabled={steps.length === 1} onClick={() => { steps.splice(i, 1); save() }}>删除步骤</Button>
      </div>
      {(['action', 'expected'] as const).map(field => <Input.TextArea key={field} autoSize={{ maxRows: 6 }}
        aria-label={`步骤 ${i + 1} · ${field === 'action' ? '操作' : '预期'}`} value={step[field]}
        onChange={event => { step[field] = event.target.value; save() }} />)}
    </div>)}
    <Button size="small" onClick={() => insert(steps.length)}>添加步骤</Button>
  </div>
}

export function EvidenceReview({ content, onChange }: { content: string; onChange?: (value: string) => void }) {
  const { doc } = readCases(content)
  const pending = doc.acceptanceEvidence?.filter(g => g.status === 'needs_review')
  if (!pending?.length) return null
  return <div className="max-h-40 overflow-y-auto px-3 py-2 text-xs">
    {pending.map(goal => <div key={goal.id}>
      <strong>{goal.id} · {goal.expected}</strong> {goal.reviewReason}
      {(goal.evidence.length ? goal.evidence : [null]).map((link, i) => <div key={i} className="flex flex-wrap items-center gap-2 text-app-surface-text">
        {link?.reviewReason}
        {onChange && <Select className="min-w-64" size="small" aria-label={`重新绑定 ${goal.id} 步骤 ${i + 1}`} placeholder="重新绑定步骤"
          options={doc.cases.flatMap((row, index) => Array.isArray(row.test_steps) && Array.isArray(row.expected_results) && row.sourcePoints?.some(ref => ref.stage === 'case_names' && goal.pointIds.includes(ref.pointId))
            ? row.test_steps.map((text, pos) => ({ value: `${index}:${pos}`, label: `${row.case_title} · ${pos + 1}. ${text} → ${row.expected_results[pos]}` })) : [])}
          onChange={value => { const [index, pos] = value.split(':').map(Number); onChange(rebindStep(content, goal.id, i, index, pos)) }} />}
      </div>)}
    </div>)}
  </div>
}
