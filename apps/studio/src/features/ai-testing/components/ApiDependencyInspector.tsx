import { Button, Form, Input, Select, Tag } from 'antd'
import { useState } from 'react'
import { randomId } from '@/shared/utils/crypto'
import type { DependencyGap, DependencyRelation, DependencyScenario, ScenarioInput } from '../api/apiDependency.contract'
import type { DependencyFieldEditor } from '../hooks/useDependencyFieldDraft'
import { groupedRelations, relationKindLabel } from '../utils/dependencyGraph'
import { matchActionsClass, matchHeadingClass } from './apiMatchLayout'

type Label = (interfaceId: string) => { title: string; caption: string }
const requestPointer = /^\/(?:path|query|header|body)\/.+/
const responsePointer = /^\//
const kinds = [{ value: 'data', label: '字段绑定' }, { value: 'state', label: '状态前置' }]
const required = [{ required: true, whitespace: true }]

export function DependencyEvidence({ value }: { value: { source: string; evidenceRefs: string[]; note?: string | null } }) {
  return <div className="space-y-1 text-xs text-(--srf-text-secondary)">
    <Tag color={value.source === 'automatic' ? 'blue' : undefined}>{value.source === 'automatic' ? '自动匹配' : '手动编辑'}</Tag>
    {value.note && <p className="[overflow-wrap:anywhere]">{value.note}</p>}
    {value.evidenceRefs.length > 0 && <details>
      <summary className="cursor-pointer">匹配依据</summary>
      <ul className="my-1 list-inside list-disc">
        {value.evidenceRefs.map(reference => <li key={reference} className="[overflow-wrap:anywhere]">{reference}</li>)}
      </ul>
    </details>}
  </div>
}

type Fields = { kind: 'data' | 'state'; fromPointer: string; toPointer?: string; equals?: string; constraintId?: string; note?: string }
type ConstraintOption = { label: string; value: string }

function stateConstraintOptions(gaps: DependencyGap[], toStepId: string): ConstraintOption[] {
  const options = new Map<string, string>()
  for (const gap of gaps) {
    const id = gap.constraintId
    if (!id || gap.stepId !== toStepId || gap.verificationMode === 'external_fact' || gap.code === 'invalid_business_review') continue
    if (!options.has(id) || gap.code === 'unverified_business_precondition') options.set(id, gap.detail)
  }
  return [...options].map(([value, label]) => ({ value, label }))
}

function RelationFields({ relation, fromStepId, toStepId, constraints, editor, editable, onApply, onCancel }: {
  relation?: DependencyRelation
  fromStepId: string
  toStepId: string
  constraints: ConstraintOption[]
  editor: DependencyFieldEditor
  editable: boolean
  onApply: (relation: DependencyRelation) => void
  onCancel: () => void
}) {
  const [form] = Form.useForm<Fields>()
  const kind = Form.useWatch('kind', form) ?? (relation?.kind === 'state' ? 'state' : 'data')
  const initialValues: Partial<Fields> = { kind, note: relation?.note ?? undefined,
    ...(relation?.kind === 'data' ? relation.binding : relation?.kind === 'state'
      ? { fromPointer: relation.condition?.pointer, equals: JSON.stringify(relation.condition?.equals), constraintId: relation.condition?.constraintId ?? undefined }
      : undefined) }
  const existingConstraint = relation?.kind === 'state' ? relation.condition?.constraintId : undefined
  const options = existingConstraint && !constraints.some(option => option.value === existingConstraint)
    ? [...constraints, { label: existingConstraint, value: existingConstraint }] : constraints
  function apply(values: Fields) {
    if (!editable) return
    const base = { dependencyId: relation?.dependencyId ?? randomId(), fromStepId, toStepId, source: 'manual' as const, evidenceRefs: [],
      ...(values.note?.trim() ? { note: values.note.trim() } : {}) }
    if ((values.kind ?? kind) === 'data') {
      onApply({ ...base, kind: 'data', binding: { fromPointer: values.fromPointer.trim(), toPointer: values.toPointer!.trim() } })
      return
    }
    try {
      const equals: unknown = JSON.parse(values.equals ?? '')
      const scalar = typeof equals === 'string' || typeof equals === 'boolean' ||
        typeof equals === 'number' && Number.isFinite(equals)
      if (!scalar) throw new Error()
      onApply({ ...base, kind: 'state', condition: { pointer: values.fromPointer.trim(), equals, constraintId: values.constraintId } })
    } catch {
      form.setFields([{ name: 'equals', errors: ['请输入 JSON 字符串、有限数字或布尔值。'] }])
    }
  }
  return <Form form={form} layout="vertical" size="small" initialValues={initialValues} onFinish={apply}
    onValuesChange={editor.markDirty}>
    <Form.Item label="关系类型" name="kind"><Select options={kinds} /></Form.Item>
    <Form.Item label={kind === 'state' ? '响应状态指针' : '响应字段指针'} name="fromPointer"
      rules={[...required, { pattern: responsePointer, message: '输入以 / 开头的响应 JSON 指针。' }]}>
      <Input placeholder={kind === 'state' ? '/data/status' : '/data/id'} />
    </Form.Item>
    {kind === 'state'
      ? <Form.Item label="期望值（JSON）" name="equals" rules={required}><Input placeholder={'"READY"'} /></Form.Item>
      : <Form.Item label="目标请求字段" name="toPointer" rules={[...required, { pattern: requestPointer, message: '使用 /path/、/query/、/header/ 或 /body/ 开头的指针。' }]}>
        <Input placeholder="/path/taskId" />
      </Form.Item>}
    {kind === 'state' && options.length > 0 && <Form.Item label="关联前置缺口" name="constraintId">
      <Select allowClear options={options} optionRender={({ data }) => <>{data.label} · {data.value}</>} />
    </Form.Item>}
    <Form.Item label="关系说明" name="note"><Input.TextArea autoSize={{ minRows: 2, maxRows: 4 }} /></Form.Item>
    <div className={matchActionsClass}>
      <Button type="primary" htmlType="submit" disabled={!editable}>应用关系</Button>
      <Button disabled={editor.conflict} onClick={onCancel}>取消</Button>
    </div>
  </Form>
}

export function ApiDependencyEdgeInspector({ scenario, members, gaps, label, editable, editor, leaveFields, onChange, onReconnect }: {
  scenario: DependencyScenario
  members: DependencyRelation[]
  gaps: DependencyGap[]
  label: Label
  editable: boolean
  editor: DependencyFieldEditor
  leaveFields: () => boolean
  onChange: (scenario: DependencyScenario) => void
  onReconnect: (end: 'source' | 'target') => void
}) {
  const [editing, setEditing] = useState<string>()
  const [first] = members
  const constraints = stateConstraintOptions(gaps, first.toStepId)
  const name = (id: string) => {
    const step = scenario.steps.find(item => item.stepId === id)
    return step ? label(step.interfaceId).title : id
  }
  function remove(ids: string[]) {
    if (!leaveFields()) return
    onChange({ ...scenario, dependencies: scenario.dependencies.filter(edge => !ids.includes(edge.dependencyId)) })
  }
  function startEditing(id: string, anchorId = id) {
    if (editing === id || !leaveFields()) return
    editor.start({ scenarioId: scenario.scenarioId, type: 'relation', id: anchorId }, () => setEditing(undefined))
    setEditing(id)
  }
  return <div className="space-y-3">
    <h3 className={`${matchHeadingClass} text-sm`}>连线配置</h3>
    <strong className="block [overflow-wrap:anywhere]">{name(first.fromStepId)} → {name(first.toStepId)}</strong>
    <div className="divide-y divide-(--srf-card-border)">
      {members.map(edge => <section key={edge.dependencyId} className="space-y-2 py-2">
        <strong className="text-xs">{relationKindLabel[edge.kind]}</strong>
        {edge.kind === 'data' && <p className="text-xs">{edge.binding ? <><code>{edge.binding.fromPointer}</code> → <code>{edge.binding.toPointer}</code></> : '尚无字段绑定'}</p>}
        {edge.kind === 'state' && <p className="text-xs">{edge.condition ? <code>{edge.condition.pointer} = {JSON.stringify(edge.condition.equals)}</code> : '尚无状态条件'}</p>}
        {edge.kind === 'state' && edge.condition?.constraintId && <p className="text-xs">
          前置约束 <code>{edge.condition.constraintId}</code>
        </p>}
        <DependencyEvidence value={edge} />
        {editable && <div className={matchActionsClass}>
          {edge.kind !== 'sequence' && <Button size="small" onClick={() => startEditing(edge.dependencyId)}>编辑{relationKindLabel[edge.kind]}</Button>}
          {members.length > 1 && <Button size="small" danger onClick={() => remove([edge.dependencyId])}>移除{relationKindLabel[edge.kind]}</Button>}
        </div>}
      </section>)}
    </div>
    {editing && <RelationFields key={editing} relation={members.find(edge => edge.dependencyId === editing)}
      fromStepId={first.fromStepId} toStepId={first.toStepId} constraints={constraints}
      editor={editor} editable={editable} onCancel={() => { editor.clear(); setEditing(undefined) }}
      onApply={edge => {
        onChange({ ...scenario, dependencies: [...scenario.dependencies.filter(item => item.dependencyId !== edge.dependencyId), edge] })
        editor.clear()
        setEditing(undefined)
      }} />}
    {editable && <>
      {!editing && <Button size="small" onClick={() => startEditing('new', first.dependencyId)}>添加字段或状态关系</Button>}
      <div className={matchActionsClass}>
        <Button size="small" onClick={() => onReconnect('source')}>重连起点</Button>
        <Button size="small" onClick={() => onReconnect('target')}>重连终点</Button>
        <Button size="small" danger onClick={() => remove(members.map(edge => edge.dependencyId))}>删除连线</Button>
      </div>
    </>}
  </div>
}

export function ApiDependencyStepInspector({ scenario, stepId, label, editable, editor, leaveFields, onChange, onDelete, onSelectRelation }: {
  scenario: DependencyScenario
  stepId: string
  label: Label
  editable: boolean
  editor: DependencyFieldEditor
  leaveFields: () => boolean
  onChange: (scenario: DependencyScenario) => void
  onDelete: () => void
  onSelectRelation: (id: string) => void
}) {
  const step = scenario.steps.find(item => item.stepId === stepId)!
  const api = label(step.interfaceId)
  const target = scenario.targetStepId === stepId
  const inputs = scenario.inputs.filter(input => input.stepId === stepId)
  const reviews = (scenario.businessReviews ?? []).filter(review => review.stepId === stepId)
  const [adding, setAdding] = useState(false)
  function closeInput() { editor.clear(); setAdding(false) }
  return <div className="space-y-3">
    <h3 className={`${matchHeadingClass} text-sm`}>接口配置</h3>
    <div className="space-y-1">
      <strong>{api.title}</strong>{target && <Tag color="blue" className="ms-2">场景目标</Tag>}
      <code className="block text-xs [overflow-wrap:anywhere]">{api.caption}</code>
      <DependencyEvidence value={step} />
    </div>
    <StepConnections scenario={scenario} stepId={stepId} label={label} onSelect={onSelectRelation} />
    <section className="space-y-2">
      <h4 className="m-0 text-xs">显式场景输入</h4>
      {inputs.length === 0 && !adding && <p className="text-xs text-(--srf-text-secondary)">暂无声明</p>}
      {inputs.map(input => <div className="flex flex-wrap items-center justify-between gap-1 border-b border-(--srf-card-border) py-1" key={input.toPointer}>
        <code className="text-xs [overflow-wrap:anywhere]">{input.name} → {input.toPointer}</code>
        {editable && <Button size="small" danger onClick={() => {
          if (leaveFields()) onChange({ ...scenario, inputs: scenario.inputs.filter(item => item !== input) })
        }}>移除输入</Button>}
      </div>)}
      {adding && <Form layout="vertical" size="small" onValuesChange={editor.markDirty} onFinish={(value: Omit<ScenarioInput, 'stepId'>) => {
        if (!editable) return
        onChange({ ...scenario, inputs: [...scenario.inputs, { ...value, stepId }] })
        closeInput()
      }}>
        <Form.Item label="输入变量名" name="name" rules={required}><Input /></Form.Item>
        <Form.Item label="目标请求字段" name="toPointer" rules={[...required, { pattern: requestPointer }]}><Input placeholder="/body/name" /></Form.Item>
        <div className={matchActionsClass}>
          <Button type="primary" htmlType="submit" disabled={!editable}>应用输入</Button>
          <Button disabled={editor.conflict} onClick={closeInput}>取消</Button>
        </div>
      </Form>}
      {editable && !adding && <Button size="small" onClick={() => {
        if (!leaveFields()) return
        editor.start({ scenarioId: scenario.scenarioId, type: 'step', id: stepId }, () => setAdding(false))
        setAdding(true)
      }}>添加场景输入</Button>}
    </section>
    {reviews.length > 0 && <section className="space-y-2">
      <h4 className="m-0 text-xs">业务前置说明</h4>
      {reviews.map(review => <div key={review.constraintId}
        className="rounded-md border border-(--srf-card-border) px-2 py-1.5">
        <p className="m-0 text-xs [overflow-wrap:anywhere]">{review.note}</p>
        <code className="text-xs text-(--srf-text-muted) [overflow-wrap:anywhere]">{review.constraintId}</code>
        {editable && <div className={matchActionsClass}>
          <Button size="small" danger aria-label={`撤销人工说明 ${review.constraintId}`} onClick={() => {
            if (!leaveFields()) return
            onChange({
              ...scenario,
              businessReviews: (scenario.businessReviews ?? []).filter(item => item !== review),
            })
          }}>撤销人工说明</Button>
        </div>}
      </div>)}
    </section>}
    {editable && <div className={matchActionsClass}>
      {!target && <Button size="small" onClick={() => { if (leaveFields()) onChange({ ...scenario, targetStepId: stepId }) }}>设为场景目标</Button>}
      <Button size="small" danger onClick={onDelete}>移除步骤</Button>
    </div>}
  </div>
}

function StepConnections({ scenario, stepId, label, onSelect }: {
  scenario: DependencyScenario
  stepId: string
  label: Label
  onSelect: (id: string) => void
}) {
  const groups = [...groupedRelations(scenario.dependencies)]
  const directions = [{ title: '上游依赖', near: 'toStepId', far: 'fromStepId' }, { title: '下游依赖', near: 'fromStepId', far: 'toStepId' }] as const
  return <div className="grid grid-cols-2 gap-2 border-y border-(--srf-card-border) py-2">
    {directions.map(({ title, near, far }) => {
      const connected = groups.filter(([, members]) => members[0][near] === stepId)
      return <section key={title} className="min-w-0">
        <h4 className="m-0 text-xs">{title} {connected.length}</h4>
        {connected.map(([id, members]) => {
          const neighbor = scenario.steps.find(item => item.stepId === members[0][far])
          return <Button key={id} type="link" size="small" className="h-auto max-w-full whitespace-normal p-0 text-left"
            onClick={() => onSelect(id)}>{neighbor ? label(neighbor.interfaceId).title : members[0][far]}</Button>
        })}
      </section>
    })}
  </div>
}
