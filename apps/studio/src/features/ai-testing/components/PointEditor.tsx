import { Button, Checkbox, Input } from 'antd'
import { useState } from 'react'
import type { PointAssertion, PointDraft, TraceablePoint } from '../utils/traceablePointsModel'

const fields = { title: '测试点标题', entry: '入口', precondition: '前置条件' } as const

export function PointEditor({ point, onSave, onCancel }: {
  point: TraceablePoint
  onSave: (draft: PointDraft) => void
  onCancel: () => void
}) {
  const { title, entry, precondition, assertions } = point
  const [draft, setDraft] = useState({ title, entry, precondition, assertions })
  const valid = draft.title.trim() && draft.entry.trim() && draft.precondition.trim()
    && draft.assertions.length && draft.assertions.every(item => item.check.trim()
      && (item.exclusionReason === undefined || item.exclusionReason.trim()))

  function change(id: string, patch: Partial<PointAssertion>) {
    setDraft({ ...draft, assertions: draft.assertions.map(item => item.id === id ? { ...item, ...patch } : item) })
  }

  function add() {
    const sequence = Math.max(0, ...[...assertions, ...draft.assertions].map(item => Number(item.id.split('.a')[1]) || 0)) + 1
    const item = { id: `${point.rawId}.a${sequence}`, check: '', materialBlockIds: point.refs.materialBlockIds }
    setDraft({ ...draft, assertions: [...draft.assertions, item] })
  }

  return <div className="nodrag nopan grid gap-2 text-xs">
    {(Object.keys(fields) as (keyof typeof fields)[]).map(key => <label key={key}>{fields[key]}
      <Input.TextArea autoSize={{ maxRows: 4 }} value={draft[key]} aria-label={fields[key]}
        onChange={event => setDraft({ ...draft, [key]: event.target.value })} />
    </label>)}
    {draft.assertions.map((item, index) => <div key={item.id} className="grid gap-1 border-t border-app-surface-border pt-2">
      <div className="flex items-center justify-between">
        <strong>断言 {index + 1}</strong>
        <Checkbox checked={item.exclusionReason !== undefined} onChange={event =>
          change(item.id, { exclusionReason: event.target.checked ? '' : undefined })}>排除</Checkbox>
        <Button size="small" danger disabled={draft.assertions.length === 1}
          onClick={() => setDraft({ ...draft, assertions: draft.assertions.filter(row => row !== item) })}>删除断言</Button>
      </div>
      <Input.TextArea autoSize={{ maxRows: 5 }} aria-label={`断言 ${index + 1}`} value={item.check}
        onChange={event => change(item.id, { check: event.target.value })} />
      {item.exclusionReason !== undefined && <Input aria-label={`排除原因 ${index + 1}`} placeholder="填写排除原因"
        value={item.exclusionReason} onChange={event => change(item.id, { exclusionReason: event.target.value })} />}
    </div>)}
    <Button size="small" onClick={add}>添加断言</Button>
    <span className="text-app-surface-text-muted">修改后审查状态会重置为自审</span>
    <div className="flex gap-2">
      <Button size="small" type="primary" disabled={!valid} onClick={() => onSave(draft)}>保存修改</Button>
      <Button size="small" onClick={onCancel}>取消</Button>
    </div>
  </div>
}
