import { Alert, Button, Empty, Input, Modal, Popconfirm, Select, Tag } from 'antd'
import { useMemo, useState } from 'react'
import { randomId } from '@/shared/utils/crypto'
import type { ApiInterfaceListItem } from '@/features/interface-library/types'
import type { DependencyGap, DependencyGraph, DependencyScenario, DependencyValidation, ScenarioCollectionSource } from '../api/apiDependency.contract'
import type { InterfaceConfigItem } from '../api/interfaceConfig.api'
import { changeConnection, groupedRelations, relationKey, removeDependencyStep } from '../utils/dependencyGraph'
import { ApiDependencyCanvas, type ConnectionPick, type GraphSelection } from './ApiDependencyCanvas'
import { ApiDependencyEdgeInspector, ApiDependencyStepInspector } from './ApiDependencyInspector'
import { ApiInterfaceSelector } from './ApiInterfaceSelector'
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
  canImport: boolean
  editable: boolean
  dirty: boolean
  stale: boolean
  busy: boolean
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

function ScenarioGaps({ gaps, scene, dirty, label, onLocate }: {
  gaps: DependencyGap[]
  scene: DependencyScenario
  dirty: boolean
  label: (id: string) => { title: string }
  onLocate: (item: GraphSelection) => void
}) {
  if (!gaps.length) return null
  return <div className="rounded-lg border border-(--srf-card-border) p-2">
    <strong className="text-xs">{dirty ? '上次校验缺口' : '场景缺口'}</strong>
    <ul className="my-1 list-inside list-disc text-xs [overflow-wrap:anywhere]">
      {gaps.map((gap, index) => {
        const edge = scene.dependencies.find(item => item.dependencyId === gap.dependencyId)
        const step = scene.steps.find(item => item.stepId === gap.stepId)
        const selected = edge ? { type: 'edge' as const, id: relationKey(edge.fromStepId, edge.toStepId) }
          : step ? { type: 'step' as const, id: step.stepId } : undefined
        return <li key={index}>{gap.detail}{gap.field && <> · <code>{gap.field}</code></>}
          {selected && <Button type="link" size="small" onClick={() => onLocate(selected)}>
            定位{edge ? '连线' : label(step!.interfaceId).title}
          </Button>}
        </li>
      })}
    </ul>
  </div>
}

export function ApiDependencyWorkspace({
  requirementId, projectId, items, graph, validation, unsavedValidation, adopted, canImport, editable, dirty, stale, busy, onChange, onSave, onDiscard,
}: Props) {
  const [activeId, setActiveId] = useState<string>()
  const [selections, setSelections] = useState<Record<string, GraphSelection | undefined>>({})
  const [pick, setPick] = useState<ConnectionPick | null>(null)
  const [overlay, setOverlay] = useState<Overlay>()
  const [feedback, setFeedback] = useState('')
  const [locate, setLocate] = useState<(GraphSelection & { nonce: string; scenarioId: string })>()
  const [added, setAdded] = useState<Record<string, ApiInterfaceListItem>>({})
  const scene = graph.scenarios.find(item => item.scenarioId === activeId) ?? graph.scenarios[0]
  const scenarioId = scene?.scenarioId
  const selection = scenarioId ? selections[scenarioId] : undefined
  const members = selection?.type === 'edge' && scene ? groupedRelations(scene.dependencies).get(selection.id) : undefined
  const chosenStep = selection?.type === 'step' ? scene?.steps.find(step => step.stepId === selection.id) : undefined
  const status = (unsavedValidation ?? validation)?.scenarios.find(item => item.scenarioId === scenarioId)
  const gaps = status?.gaps ?? []
  const ready = !dirty && status?.status === 'ready'
  const canEdit = editable && !busy && !stale
  const identity = adopted && ready && scenarioId ? { ...adopted, scenarioId } : undefined
  const byInterfaceId = useMemo(() => new Map(items.map(item => [item.interfaceId, item])), [items])
  const label = (id: string) => interfaceLabel(byInterfaceId.get(id) ?? added[id], id)
  function select(value?: GraphSelection) {
    if (!scenarioId) return
    setSelections(previous => {
      const selected = previous[scenarioId]
      return selected?.id === value?.id && selected?.type === value?.type ? previous : { ...previous, [scenarioId]: value }
    })
  }
  function update(value: DependencyScenario) {
    if (!canEdit) return
    onChange({ ...graph, scenarios: graph.scenarios.map(item => item.scenarioId === value.scenarioId ? value : item) })
  }
  function connect(from: string, to: string, previous?: string) {
    if (!scene || !canEdit) return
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
    if (!scene || !canEdit) return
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
    if (!canEdit || !scenarioId) return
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
        {graph.scenarios.length > 0 && <Select aria-label="业务场景" value={scenarioId}
          className="w-52 max-w-full" options={graph.scenarios.map(item => ({ value: item.scenarioId, label: item.title }))}
          onChange={id => { setActiveId(id); setPick(null); setFeedback('') }} />}
        {canEdit && <Button size="small" onClick={() => setOverlay({ kind: 'scenario' })}>添加场景</Button>}
        {dirty && <Button size="small" disabled={busy} onClick={() => { setPick(null); setFeedback(''); onDiscard() }}>放弃草稿</Button>}
        {editable && <Button size="small" type="primary" disabled={!dirty || !canEdit} loading={busy} onClick={onSave}>保存草稿</Button>}
      </div>
    </div>
    {stale && <Alert type="warning" showIcon title="候选版本已更新，请放弃旧草稿并在最新版本复核。" />}
    {scene ? <>
      <div className="flex flex-wrap items-center gap-2 text-xs text-(--srf-text-secondary)">
        <Tag color={ready ? 'green' : 'orange'}>{dirty ? '待保存校验' : ready ? '依赖已校验' : '有待核验的依赖'}</Tag>
        {ready && !adopted && <span>采用该版本后可生成场景预览。</span>}
        {identity && <ApiScenarioCollection key={JSON.stringify(identity)} source={identity} requirementId={requirementId} canImport={canImport} />}
        {canEdit && <Popconfirm title="移除当前场景及其关系？" onConfirm={removeScenario}>
          <Button size="small" type="text" danger>移除场景</Button>
        </Popconfirm>}
      </div>
      <ScenarioGaps gaps={gaps} scene={scene} dirty={dirty} label={label} onLocate={item => {
        select(item)
        setLocate({ ...item, scenarioId: scene.scenarioId, nonce: randomId() })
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
            onAdd={() => setOverlay({ kind: 'interface', scenarioId: scene.scenarioId })}
            onMove={positions => update({ ...scene, steps: scene.steps.map(step => positions[step.stepId]
              ? { ...step, position: positions[step.stepId] } : step) })} />
          <div role="status" className="min-h-7 border-t border-(--srf-card-border) px-2 py-1 text-xs [overflow-wrap:anywhere]">
            {feedback || (pick ? `选择${pick.end === 'source' ? '输出' : '输入'}连接点。` : `${scene.steps.length} 个调用步骤 · ${groupedRelations(scene.dependencies).size} 条连线`)}
          </div>
        </section>
        <aside className="min-w-0 rounded-xl border border-(--srf-card-border) p-3 [overflow-wrap:anywhere]" aria-label="关系配置">
          {members ? <ApiDependencyEdgeInspector key={selection!.id} scenario={scene} members={members} label={label}
            editable={canEdit} onChange={update} onReconnect={end => {
              setFeedback('')
              setPick({ end, edgeId: selection!.id, fixedId: end === 'source' ? members[0].toStepId : members[0].fromStepId })
            }} />
            : chosenStep ? <ApiDependencyStepInspector key={chosenStep.stepId} scenario={scene} stepId={chosenStep.stepId}
              label={label} editable={canEdit} onChange={update} onDelete={() => remove({ type: 'step', id: chosenStep.stepId })} />
              : <p className="text-xs text-(--srf-text-secondary)">选择步骤或连线查看配置。</p>}
        </aside>
      </div>
    </> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={canEdit ? '尚无场景，可添加场景并从接口库选择步骤。' : '暂无场景。'} />}
    {overlay && <GraphOverlays overlay={overlay} canEdit={canEdit} projectId={projectId} requirementId={requirementId}
      onClose={() => setOverlay(undefined)} onScenario={addScenario} onInterface={addStep} />}
  </section>
}
