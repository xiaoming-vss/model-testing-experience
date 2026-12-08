import { Alert, Button, Empty, Input, Modal, Popconfirm, Select, Tag } from 'antd'
import { useEffect, useMemo, useState } from 'react'
import { randomId } from '@/shared/utils/crypto'
import type { ApiInterfaceListItem } from '@/features/interface-library/types'
import type { DependencyGap, DependencyGraph, DependencyRelation, DependencyScenario, DependencyValidation, ScenarioCollectionSource } from '../api/apiDependency.contract'
import type { InterfaceConfigItem } from '../api/interfaceConfig.api'
import type { DependencyFieldEditor } from '../hooks/useDependencyFieldDraft'
import { changeConnection, groupedRelations, relationKey, removeDependencyStep } from '../utils/dependencyGraph'
import { ApiDependencyCanvas, type ConnectionPick, type GraphSelection } from './ApiDependencyCanvas'
import { ApiDependencyEdgeInspector, ApiDependencyStepInspector } from './ApiDependencyInspector'
import { ApiInterfaceSelector } from './ApiInterfaceSelector'
import { InterfaceConfigSelectionRows } from './InterfaceConfigSelection'
import { ApiScenarioCollection } from './ApiScenarioCollection'
import { matchActionsClass, matchHeadingClass, matchToolbarClass } from './apiMatchLayout'

type Props = {
  requirementId: string
  projectId: string
  items: InterfaceConfigItem[]
  graph: DependencyGraph
  validation?: DependencyValidation | null
  unsavedValidation?: DependencyValidation
  adopted?: Omit<ScenarioCollectionSource, 'scenarioId'>
  currentSource: boolean
  canImport: boolean
  editable: boolean
  canRemove: boolean
  onRemoveInterface: (interfaceId: string) => void
  highlightInterfaceId?: string
  dirty: boolean
  stale: boolean
  busy: boolean
  blocked: boolean
  fieldDirty: boolean
  editor: DependencyFieldEditor
  leaveFields: () => boolean
  onDiscardFields: () => void
  onChange: (graph: DependencyGraph) => void
  onSave: () => void
  onDiscard: () => void
}
type Overlay = { kind: 'scenario' } | { kind: 'interface'; scenarioId: string }

function interfaceLabel(item: InterfaceConfigItem | ApiInterfaceListItem | undefined, id: string) {
  if (item && 'availability' in item && item.availability === 'unavailable') return { title: '接口不可用', caption: id }
  return { title: item?.name ?? id, caption: [item?.method, item?.path].filter(Boolean).join(' ') || id }
}

function GraphOverlays({ overlay, canEdit, projectId, requirementId, onClose, onScenario, onInterface }: {
  overlay?: Overlay
  canEdit: boolean
  projectId: string
  requirementId: string
  onClose: () => void
  onScenario: (name: string) => void
  onInterface: (row: ApiInterfaceListItem) => void
}) {
  const [title, setTitle] = useState('')
  const [row, setRow] = useState<ApiInterfaceListItem>()
  return <>
    <Modal open={overlay?.kind === 'scenario'} title="添加场景" okText="添加场景" destroyOnHidden
      onCancel={onClose} onOk={() => onScenario(title)} okButtonProps={{ disabled: !canEdit || !title.trim() }}>
      <label>场景名称<Input value={title} onChange={event => setTitle(event.target.value)} maxLength={160} /></label>
    </Modal>
    <Modal open={overlay?.kind === 'interface'} title="从接口库添加步骤" cancelText="取消补选" destroyOnHidden
      onCancel={onClose} onOk={() => { if (row) onInterface(row) }} okText="添加到画布" okButtonProps={{ disabled: !canEdit || !row }}>
      <ApiInterfaceSelector autoFocus single projectId={projectId} requirementId={requirementId} disabled={!canEdit}
        value={row ? [row.interfaceId] : []} onSelectionRows={rows => setRow(rows[0])} />
    </Modal>
  </>
}

function ScenarioGaps({ gaps, scene, dirty, label, onLocate, onRevoke }: {
  gaps: DependencyGap[]
  scene: DependencyScenario
  dirty: boolean
  label: (id: string) => { title: string }
  onLocate: (item: GraphSelection) => void
  onRevoke?: (scene: DependencyScenario) => void
}) {
  if (!gaps.length) return null
  return <div className="rounded-lg border border-(--srf-card-border) p-2">
    <strong className="text-xs">{dirty ? '上次校验缺口' : '场景缺口'}</strong>
    <ul className="my-1 list-inside list-disc text-xs [overflow-wrap:anywhere]">
      {gaps.map((gap, index) => {
        const invalidReview = gap.code === 'invalid_business_review'
        const review = invalidReview && scene.businessReviews?.find(item => item.stepId === gap.stepId && item.constraintId === gap.constraintId)
        const edge = !invalidReview && scene.dependencies.find(item => item.dependencyId === gap.dependencyId ||
          gap.constraintId && item.kind === 'state' && item.toStepId === gap.stepId && item.condition?.constraintId === gap.constraintId)
        const step = scene.steps.find(item => item.stepId === gap.stepId)
        const selected = edge ? { type: 'edge' as const, id: relationKey(edge.fromStepId, edge.toStepId) }
          : step ? { type: 'step' as const, id: step.stepId } : undefined
        return <li key={index}>{gap.detail}{gap.field && <> · <code>{gap.field}</code></>}
          {gap.constraintId && !invalidReview && <span className="ms-2 text-(--srf-text-secondary)">
            {gap.verificationMode === 'external_fact' ? '需核对外部事实' : '需在入线配置可执行的状态检查'}
          </span>}
          {selected && <Button type="link" size="small" onClick={() => onLocate(selected)}>
            定位{edge ? '连线' : label(step!.interfaceId).title}
          </Button>}
          {review && <div className="mt-1">
            <span>原人工说明 · {review.note} · <code>{review.constraintId}</code></span>
            {onRevoke && <Button size="small" type="link" danger onClick={() =>
              onRevoke({ ...scene, businessReviews: scene.businessReviews?.filter(item => item !== review) })}>
              撤销失效说明
            </Button>}
          </div>}
        </li>
      })}
    </ul>
  </div>
}

function useGraphSelection(scenarioId: string | undefined, leaveFields: () => boolean) {
  const [selections, setSelections] = useState<Record<string, GraphSelection | undefined>>({})
  const selection = scenarioId ? selections[scenarioId] : undefined
  function select(value?: GraphSelection) {
    if (!scenarioId) return false
    if (selection?.id === value?.id && selection?.type === value?.type) return true
    if (!leaveFields()) return false
    setSelections(previous => ({ ...previous, [scenarioId]: value }))
    return true
  }
  return { selection, select }
}

function UnassignedInterfaces({ items, canRemove, onRemove, highlightId }: {
  items: InterfaceConfigItem[]
  canRemove: boolean
  onRemove: (interfaceId: string) => void
  highlightId?: string
}) {
  const [open, setOpen] = useState(Boolean(highlightId))
  useEffect(() => { if (highlightId) setOpen(true) }, [highlightId])
  if (!items.length) return null
  return <details open={open} onToggle={event => setOpen(event.currentTarget.open)} className="rounded-xl border border-dashed border-(--srf-card-border) bg-(--srf-card) px-3">
    <summary className="cursor-pointer py-2 text-xs font-medium">
      未编入场景的接口 <Tag className="m-0 ms-1">{items.length}</Tag>
    </summary>
    <p className="m-0 pb-1 text-xs text-(--srf-text-secondary)">
      这些接口在配置选集里，但没有被任何场景步骤引用。移除只影响配置选集，不会改动已编入场景的步骤。
    </p>
    <InterfaceConfigSelectionRows items={items} canRemove={canRemove} onRemove={onRemove} highlightId={highlightId} />
  </details>
}

type InspectorProps = {
  scenarioId?: string
  scene: DependencyScenario
  selection?: GraphSelection
  members?: DependencyRelation[]
  chosenStep?: DependencyScenario['steps'][number]
  gaps: DependencyGap[]
  stale: boolean
  canEdit: boolean
  canRemove: boolean
  editor: DependencyFieldEditor
  leaveFields: () => boolean
  label: (id: string) => { title: string; caption: string }
  onDiscardFields: () => void
  onUpdate: (scene: DependencyScenario) => void
  onRemove: (selection: GraphSelection) => void
  onReconnect: (end: 'source' | 'target') => void
  onRemoveInterface: (interfaceId: string) => void
}

function ScenarioInspector({ scenarioId, scene, selection, members, chosenStep, gaps, stale, canEdit, canRemove, editor, leaveFields, label,
  onDiscardFields, onUpdate, onRemove, onReconnect, onRemoveInterface }: InspectorProps) {
  return <aside className="min-w-0 rounded-xl border border-(--srf-card-border) p-3 [overflow-wrap:anywhere]" aria-label="关系配置">
    {editor.conflict && <Alert type="warning" showIcon className="mb-3" title="依赖图版本或所选关系已更新"
      description={<div className="space-y-2">
        <p>原版本的字段文本已保留。{stale ? '已应用的图草稿可单独放弃。' : '放弃字段修改后可查看最新版本。'}</p>
        <Button size="small" onClick={onDiscardFields}>放弃字段修改</Button>
      </div>} />}
    {members ? <ApiDependencyEdgeInspector key={`${scenarioId}:${selection!.id}`} scenario={scene} members={members} gaps={gaps} label={label}
      editor={editor} leaveFields={leaveFields}
      editable={canEdit} onChange={onUpdate} onReconnect={onReconnect} />
      : chosenStep ? <>
        <ApiDependencyStepInspector key={`${scenarioId}:${chosenStep.stepId}`} scenario={scene} stepId={chosenStep.stepId}
          editor={editor} leaveFields={leaveFields}
          label={label} editable={canEdit} onChange={onUpdate} onDelete={() => onRemove({ type: 'step', id: chosenStep.stepId })} />
        {canRemove && <div className="mt-3 border-t border-(--srf-card-border) pt-3">
          <Button size="small" danger aria-label={`从配置移除接口 ${label(chosenStep.interfaceId).title}`}
            onClick={() => onRemoveInterface(chosenStep.interfaceId)}>从配置移除接口</Button>
          <p className="m-0 mt-1 text-xs text-(--srf-text-secondary)">
            配置级移除：该接口会从选集移除，并清理所有场景中引用它的步骤、连线和场景输入；「移除步骤」只改当前场景。
          </p>
        </div>}
      </>
        : <p className="text-xs text-(--srf-text-secondary)">选择步骤或连线查看配置。</p>}
  </aside>
}

export function ApiDependencyWorkspace({
  requirementId, projectId, items, graph, validation, unsavedValidation, adopted, currentSource, canImport, editable, canRemove, onRemoveInterface,
  highlightInterfaceId, dirty, stale, busy, blocked, fieldDirty, editor, leaveFields, onDiscardFields, onChange, onSave, onDiscard,
}: Props) {
  const [activeId, setActiveId] = useState<string>()
  const [pick, setPick] = useState<ConnectionPick | null>(null)
  const [overlay, setOverlay] = useState<Overlay>()
  const [feedback, setFeedback] = useState('')
  const [locate, setLocate] = useState<(GraphSelection & { nonce: string; scenarioId: string })>()
  const [added, setAdded] = useState<Record<string, ApiInterfaceListItem>>({})
  const scene = graph.scenarios.find(item => item.scenarioId === activeId) ?? graph.scenarios[0]
  const scenarioId = scene?.scenarioId
  const { selection, select } = useGraphSelection(scenarioId, () => !editor.conflict && leaveFields())
  const members = selection?.type === 'edge' && scene ? groupedRelations(scene.dependencies).get(selection.id) : undefined
  const chosenStep = selection?.type === 'step' ? scene?.steps.find(step => step.stepId === selection.id) : undefined
  const status = (unsavedValidation ?? validation)?.scenarios.find(item => item.scenarioId === scenarioId)
  const gaps = status?.gaps ?? []
  const ready = !dirty && !fieldDirty && !editor.conflict && status?.status === 'ready'
  const canEdit = editable && !busy && !blocked && !stale && !editor.conflict
  const identity = adopted && ready && scenarioId && { ...adopted, scenarioId }
  const byInterfaceId = useMemo(() => new Map(items.map(item => [item.interfaceId, item])), [items])
  const referenced = new Set(graph.scenarios.flatMap(item => item.steps.map(step => step.interfaceId)))
  const unassigned = items.filter(item => !referenced.has(item.interfaceId))
  const label = (id: string) => interfaceLabel(byInterfaceId.get(id) ?? added[id], id)
  function update(value: DependencyScenario) {
    if (!canEdit) return
    onChange({ ...graph, scenarios: graph.scenarios.map(item => item.scenarioId === value.scenarioId ? value : item) })
  }
  function connect(from: string, to: string, previous?: string) {
    if (!scene || !canEdit || !leaveFields()) return
    const result = changeConnection(scene, from, to, previous)
    setPick(null)
    if (!result.scenario) { setFeedback(result.error ?? '无法建立连线。'); return }
    setFeedback('')
    if (result.scenario !== scene) update(result.scenario)
    select({ type: 'edge', id: result.key })
  }
  function port(id: string, end: 'source' | 'target') {
    if (!canEdit) return
    if (pick?.end === end) connect(end === 'source' ? id : pick.fixedId, end === 'target' ? id : pick.fixedId, pick.edgeId)
    else if (end === 'source' && !pick?.edgeId) {
      setPick({ fixedId: id, end: 'target' })
      setFeedback('')
    } else setFeedback(pick ? '请选择新的输出连接点。' : '请先选择输出连接点。')
  }
  function remove(item: GraphSelection) {
    if (!scene || !canEdit || !leaveFields()) return
    update(item.type === 'step' ? removeDependencyStep(scene, item.id) : {
      ...scene, dependencies: scene.dependencies.filter(edge => relationKey(edge.fromStepId, edge.toStepId) !== item.id),
    })
    setFeedback('')
    setPick(null)
    select()
  }
  function addScenario(title: string) {
    const value = title.trim()
    if (!canEdit || !value) return
    const id = randomId()
    onChange({ ...graph, scenarios: [...graph.scenarios, { scenarioId: id, title: value, targetStepId: null, steps: [], dependencies: [], inputs: [] }] })
    setActiveId(id)
    setPick(null)
    setFeedback('')
    setOverlay(undefined)
  }
  function addStep(pickedRow: ApiInterfaceListItem) {
    if (!canEdit || !scene || overlay?.kind !== 'interface' || overlay.scenarioId !== scene.scenarioId) return
    const stepId = randomId()
    const { interfaceId } = pickedRow
    setAdded(previous => ({ ...previous, [interfaceId]: pickedRow }))
    update({ ...scene, steps: [...scene.steps, { stepId, interfaceId, source: 'manual', evidenceRefs: [] }] })
    select({ type: 'step', id: stepId })
    setOverlay(undefined)
    setFeedback('')
  }
  function removeScenario() {
    if (!canEdit || !scenarioId || !leaveFields()) return
    onChange({ ...graph, scenarios: graph.scenarios.filter(item => item.scenarioId !== scenarioId) })
    setPick(null)
    setFeedback('')
    setActiveId(undefined)
  }
  return <section aria-label="接口依赖图" className="tp-surface min-w-0 space-y-3" onKeyDown={event => {
    if (event.key === 'Escape' && pick) { event.stopPropagation(); setPick(null) }
  }}>
    <div className={matchToolbarClass}>
      <h2 className={`${matchHeadingClass} text-sm`}>接口依赖图</h2>
      <div className={`${matchActionsClass} items-center`}>
        {graph.scenarios.length > 0 && <Select aria-label="业务场景" value={scenarioId} disabled={editor.conflict}
          className="w-52 max-w-full" options={graph.scenarios.map(item => ({ value: item.scenarioId, label: item.title }))}
          onChange={id => { if (leaveFields()) { setActiveId(id); setPick(null); setFeedback('') } }} />}
        {canEdit && <Button size="small" onClick={() => { if (leaveFields()) setOverlay({ kind: 'scenario' }) }}>添加场景</Button>}
        {dirty && <Button size="small" disabled={busy || editor.conflict} onClick={() => {
          if (leaveFields()) { setPick(null); setFeedback(''); onDiscard() }
        }}>放弃草稿</Button>}
        {editable && <Button size="small" type="primary" disabled={!dirty || !canEdit || fieldDirty} loading={busy} onClick={onSave}>保存草稿</Button>}
      </div>
    </div>
    {stale && <Alert type="warning" showIcon title="候选版本已更新，请放弃旧草稿并在最新版本复核。" />}
    {scene ? <>
      <div className="flex flex-wrap items-center gap-2 text-xs text-(--srf-text-secondary)">
        <Tag color={ready ? 'green' : 'orange'}>{fieldDirty ? '待应用字段' : dirty ? '待保存校验' : ready ? '依赖已校验' : '有待核验的依赖'}</Tag>
        {ready && !adopted && <span>采用该版本后可生成场景预览。</span>}
        {identity && <ApiScenarioCollection key={JSON.stringify([currentSource, identity])} {...{ source: identity, currentSource, requirementId, canImport }} />}
        {canEdit && <Popconfirm title="移除当前场景及其关系？" onConfirm={removeScenario}>
          <Button size="small" type="text" danger>移除场景</Button>
        </Popconfirm>}
      </div>
      <ScenarioGaps gaps={gaps} scene={scene} dirty={dirty} label={label}
        onRevoke={canEdit ? next => { if (leaveFields()) update(next) } : undefined} onLocate={item => {
        if (select(item)) setLocate({ ...item, scenarioId: scene.scenarioId, nonce: randomId() })
      }} />
      <div className="grid min-w-0 gap-3 xl:grid-cols-[minmax(0,1fr)_minmax(15rem,27%)]">
        <section className="min-w-0 overflow-hidden rounded-xl border border-(--srf-card-border)">
          <header className="flex flex-wrap items-center gap-2 border-b border-(--srf-card-border) p-2 text-xs">
            <strong>依赖画布</strong>
            {canEdit && <span className="text-(--srf-text-secondary)">拖动卡片摆放 · 拖线或先选输出再选输入</span>}
            {pick && <Button size="small" onClick={() => setPick(null)}>取消连线</Button>}
          </header>
          <ApiDependencyCanvas key={scenarioId} scenario={scene} editable={canEdit} selection={selection} picking={pick}
            locate={locate?.scenarioId === scenarioId ? locate : undefined}
            label={label} onSelect={select} onPort={port} onConnect={connect} onDelete={remove}
            onAdd={() => { if (leaveFields()) setOverlay({ kind: 'interface', scenarioId: scene.scenarioId }) }}
            onMove={positions => update({ ...scene, steps: scene.steps.map(step => positions[step.stepId]
              ? { ...step, position: positions[step.stepId] } : step) })} />
          <div role="status" className="min-h-7 border-t border-(--srf-card-border) px-2 py-1 text-xs [overflow-wrap:anywhere]">
            {feedback || (pick ? `选择${pick.end === 'source' ? '输出' : '输入'}连接点。` : `${scene.steps.length} 个调用步骤 · ${groupedRelations(scene.dependencies).size} 条连线`)}
          </div>
        </section>
        <ScenarioInspector scenarioId={scenarioId} scene={scene} selection={selection} members={members} chosenStep={chosenStep}
          gaps={gaps} stale={stale} canEdit={canEdit} canRemove={canRemove} editor={editor} leaveFields={leaveFields}
          label={label} onDiscardFields={onDiscardFields} onUpdate={update} onRemove={remove}
          onReconnect={end => {
            if (!leaveFields()) return
            setFeedback('')
            setPick({ end, edgeId: selection!.id, fixedId: end === 'source' ? members![0].toStepId : members![0].fromStepId })
          }} onRemoveInterface={onRemoveInterface} />
      </div>
    </> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={canEdit ? '尚无场景，可添加场景并从接口库选择步骤。' : '暂无场景。'} />}
    <UnassignedInterfaces items={unassigned} canRemove={canRemove} onRemove={onRemoveInterface} highlightId={highlightInterfaceId} />
    {overlay && <GraphOverlays overlay={overlay} canEdit={canEdit} projectId={projectId} requirementId={requirementId}
      onClose={() => setOverlay(undefined)} onScenario={addScenario} onInterface={addStep} />}
  </section>
}
