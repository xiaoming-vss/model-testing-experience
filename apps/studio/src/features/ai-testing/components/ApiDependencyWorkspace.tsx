import { ApartmentOutlined, MenuUnfoldOutlined, PlusOutlined } from '@ant-design/icons'
import { Alert, Button, Empty, Input, Modal } from 'antd'
import { useEffect, useMemo, useRef, useState } from 'react'
import { randomId } from '@/shared/utils/crypto'
import type { ApiInterfaceListItem } from '@/features/interface-library/types'
import type { DependencyGraph, DependencyScenario, DependencyValidation, ScenarioCollectionSource } from '../api/apiDependency.contract'
import type { InterfaceConfigItem } from '../api/interfaceConfig.api'
import type { DependencyFieldEditor } from '../hooks/useDependencyFieldDraft'
import { changeConnection, groupedRelations, relationKey, removeDependencyStep } from '../utils/dependencyGraph'
import { ApiDependencyCanvas, type ConnectionPick, type GraphSelection } from './ApiDependencyCanvas'
import { InspectorDock, ScenarioInspector } from './ApiDependencyScenarioInspector'
import { ApiInterfaceSelector } from './ApiInterfaceSelector'
import { InterfaceConfigWorkbench } from './InterfaceConfigWorkbench'
import { ApiScenarioCollection } from './ApiScenarioCollection'
import { matchActionsClass } from './apiMatchLayout'
import styles from '../styles/interface-config-workspace.module.css'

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
  restoredInterfaceId?: string
  locatedInterface?: { interfaceId: string }
  dirty: boolean
  stale: boolean
  busy: boolean
  blocked: boolean
  fieldDirty: boolean
  editor: DependencyFieldEditor
  leaveFields: () => boolean
  onDiscardFields: () => void
  onChange: (graph: DependencyGraph) => void
  focus?: { scenarioId: string; selection?: GraphSelection; nonce: string }
}
type Overlay = { kind: 'scenario' } | { kind: 'interface'; scenarioId: string }

function interfaceLabel(item: InterfaceConfigItem | ApiInterfaceListItem | undefined, id: string) {
  const absolute = item && 'fullPath' in item ? item.fullPath : undefined
  const path = item?.path || absolute || id
  const fullPath = absolute || path
  return { title: item?.name || (item ? '接口不可用' : id), method: item?.method, path, fullPath,
    caption: [item?.method, fullPath].filter(Boolean).join(' ') }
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
    <Modal open={overlay?.kind === 'scenario'} title="添加场景" okText="添加场景" destroyOnHidden className={`tp-surface ${styles.surface}`}
      onCancel={onClose} onOk={() => onScenario(title)} okButtonProps={{ disabled: !canEdit || !title.trim() }}>
      <label>场景名称<Input value={title} onChange={event => setTitle(event.target.value)} maxLength={160} /></label>
    </Modal>
    <Modal open={overlay?.kind === 'interface'} title="从接口库添加步骤" cancelText="取消补选" destroyOnHidden className={`tp-surface ${styles.surface}`}
      onCancel={onClose} onOk={() => { if (row) onInterface(row) }} okText="添加到画布" okButtonProps={{ disabled: !canEdit || !row }}>
      <ApiInterfaceSelector autoFocus single projectId={projectId} requirementId={requirementId} disabled={!canEdit}
        value={row ? [row.interfaceId] : []} onSelectionRows={rows => setRow(rows[0])} />
    </Modal>
  </>
}

type SelectionRequest = { value?: GraphSelection; external?: boolean }

/** One selection request per scenario; every click stores a fresh request object, so
 *  re-selecting the chosen node reopens the narrow-screen inspector after it was dismissed. */
function useGraphSelection(scenarioId: string | undefined, leaveFields: () => boolean) {
  const [requests, setRequests] = useState<Record<string, SelectionRequest>>({})
  const request = scenarioId ? requests[scenarioId] : undefined
  function selectFor(target: string, value?: GraphSelection, external = false) {
    const current = requests[target]?.value
    const same = current?.id === value?.id && current?.type === value?.type
    if (!same && !leaveFields()) return false
    setRequests(previous => ({ ...previous, [target]: { value, external } }))
    return true
  }
  return { selection: request?.value, request,
    select: (value?: GraphSelection) => scenarioId ? selectFor(scenarioId, value) : false, selectFor }
}

function useFocusRequest(focus: Props['focus'], apply: (focus: NonNullable<Props['focus']>) => void) {
  const seen = useRef('')
  useEffect(() => {
    if (!focus || seen.current === focus.nonce) return
    seen.current = focus.nonce
    apply(focus)
  }, [focus, apply])
}

function useInspectorSheet(request: SelectionRequest | undefined, narrow: boolean) {
  const [dismissed, setDismissed] = useState<SelectionRequest>()
  return [Boolean(request?.value) && request !== dismissed && !(narrow && request?.external), () => setDismissed(request)] as const
}

function useNarrowScreen(query = '(max-width: 900px)') {
  const [narrow, setNarrow] = useState(false)
  useEffect(() => {
    if (typeof window.matchMedia !== 'function') return
    const media = window.matchMedia(query)
    const update = () => setNarrow(media.matches)
    update()
    media.addEventListener?.('change', update)
    return () => media.removeEventListener?.('change', update)
  }, [query])
  return narrow
}

function useScenarioWorkspace({ graph, editor, leaveFields, focus, locatedInterface, restoredInterfaceId }: Pick<Props,
  'graph' | 'editor' | 'leaveFields' | 'focus' | 'locatedInterface' | 'restoredInterfaceId'>) {
  const [activeId, setActiveId] = useState<string>()
  const [pick, setPick] = useState<ConnectionPick | null>(null)
  const [overlay, setOverlay] = useState<Overlay>()
  const [feedback, setFeedback] = useState('')
  const [linkMode, setLinkMode] = useState(false)
  const [railCollapsed, setRailCollapsed] = useState(false)
  const [railDrawer, setRailDrawer] = useState(false)
  const [locate, setLocate] = useState<(GraphSelection & { nonce: string; scenarioId: string })>()
  const [added, setAdded] = useState<Record<string, ApiInterfaceListItem>>({})
  const scene = graph.scenarios.find(item => item.scenarioId === activeId) ?? graph.scenarios[0]
  const scenarioId = scene?.scenarioId
  const { selection, request, select, selectFor } = useGraphSelection(scenarioId, () => !editor.conflict && leaveFields())
  const members = selection?.type === 'edge' && scene ? groupedRelations(scene.dependencies).get(selection.id) : undefined
  const chosenStep = selection?.type === 'step' ? scene?.steps.find(step => step.stepId === selection.id) : undefined
  const narrow = useNarrowScreen()
  const [sheetOpen, closeSheet] = useInspectorSheet(request, narrow)
  const railOpen = narrow ? railDrawer : !railCollapsed
  const closeRail = () => narrow ? setRailDrawer(false) : setRailCollapsed(true)
  useEffect(() => {
    if (!restoredInterfaceId && !locatedInterface) return
    if (narrow) setRailDrawer(true)
    else setRailCollapsed(false)
  }, [locatedInterface, restoredInterfaceId, narrow])
  useFocusRequest(focus, next => {
    if (!leaveFields()) return
    setActiveId(next.scenarioId)
    setRailDrawer(false)
    setPick(null)
    setLinkMode(false)
    selectFor(next.scenarioId, next.selection, true)
    setLocate(next.selection ? { ...next.selection, scenarioId: next.scenarioId, nonce: next.nonce } : undefined)
  })
  function selectScene(id: string) {
    if (!leaveFields()) return
    if (id !== scenarioId) {
      selectFor(id)
      setActiveId(id)
      setFeedback('')
      setPick(null)
      setLinkMode(false)
      setLocate(undefined)
    }
    setRailDrawer(false)
  }
  return { setActiveId, pick, setPick, overlay, setOverlay, feedback, setFeedback, linkMode, setLinkMode, setRailCollapsed, setRailDrawer,
    scene, scenarioId, selection, select, selectScene, members, chosenStep, narrow, railOpen, closeRail, sheetOpen, closeSheet, locate, setLocate, added, setAdded }
}

export function ApiDependencyWorkspace({
  requirementId, projectId, items, graph, validation, unsavedValidation, adopted, currentSource, canImport, editable, canRemove, onRemoveInterface,
  restoredInterfaceId, locatedInterface, dirty, stale, busy, blocked, fieldDirty, editor, leaveFields, onDiscardFields, onChange, focus,
}: Props) {
  const { setActiveId, pick, setPick, overlay, setOverlay, feedback, setFeedback, linkMode, setLinkMode, setRailCollapsed, setRailDrawer,
    scene, scenarioId, selection, select, selectScene, members, chosenStep, narrow, railOpen, closeRail, sheetOpen, closeSheet, locate, setLocate, added, setAdded } =
    useScenarioWorkspace({ graph, editor, leaveFields, focus, locatedInterface, restoredInterfaceId })
  const status = (unsavedValidation ?? validation)?.scenarios.find(item => item.scenarioId === scenarioId)
  const ready = !dirty && !fieldDirty && !editor.conflict && status?.status === 'ready'
  const canEdit = editable && !busy && !blocked && !stale && !editor.conflict
  const identity = adopted && ready && scenarioId ? { ...adopted, scenarioId } : undefined
  const byInterfaceId = useMemo(() => new Map(items.map(item => [item.interfaceId, item])), [items])
  const referenced = new Set(graph.scenarios.flatMap(item => item.steps.map(step => step.interfaceId)))
  const globallyUnassigned = items.filter(item => !referenced.has(item.interfaceId)).length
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
    setLinkMode(false)
    if (result.scenario !== scene) update(result.scenario)
    select({ type: 'edge', id: result.key })
  }
  function port(id: string, end: 'source' | 'target') {
    if (!canEdit) return
    if (pick?.end === end) connect(end === 'source' ? id : pick.fixedId, end === 'target' ? id : pick.fixedId, pick.edgeId)
    else if (end === 'source' && !pick?.edgeId && leaveFields()) {
      closeSheet()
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
    setRailDrawer(false)
    setPick(null)
    setLinkMode(false)
    setFeedback('')
    setOverlay(undefined)
  }
  function addStep(interfaceId: string, pickedRow?: ApiInterfaceListItem, position?: { x: number; y: number }) {
    if (!canEdit || !scene || !leaveFields()) return
    if (pickedRow ? overlay?.kind !== 'interface' || overlay.scenarioId !== scene.scenarioId :
      byInterfaceId.get(interfaceId)?.availability !== 'available' || scene.steps.some(step => step.interfaceId === interfaceId)) return
    const stepId = randomId()
    if (pickedRow) setAdded(previous => ({ ...previous, [interfaceId]: pickedRow }))
    update({ ...scene, steps: [...scene.steps, { stepId, interfaceId, source: 'manual', evidenceRefs: [], ...(position ? { position } : {}) }] })
    if (pickedRow) select({ type: 'step', id: stepId })
    else select()
    setOverlay(undefined)
    setRailDrawer(false)
    setPick(null)
    setLinkMode(false)
    setFeedback('')
  }
  function removeScenario() {
    if (!canEdit || !scenarioId || !leaveFields()) return
    onChange({ ...graph, scenarios: graph.scenarios.filter(item => item.scenarioId !== scenarioId) })
    setPick(null)
    setLinkMode(false)
    setFeedback('')
    setActiveId(undefined)
  }
  function openLibrary() {
    if (scene && leaveFields()) {
      setRailDrawer(false)
      setOverlay({ kind: 'interface', scenarioId: scene.scenarioId })
    }
  }
  const newScene = canEdit ? () => { if (leaveFields()) setOverlay({ kind: 'scenario' }) } : undefined
  const openRail = railOpen ? undefined : () => narrow ? setRailDrawer(true) : setRailCollapsed(false)
  const setPositions = (positions: Record<string, { x: number; y: number }>) => {
    if (scene && !fieldDirty) update({ ...scene, steps: scene.steps.map(step => positions[step.stepId]
      ? { ...step, position: positions[step.stepId] } : step) })
  }
  const canInspect = Boolean(members || chosenStep || editor.conflict)
  const pickerActive = linkMode || Boolean(pick)
  const cancelLink = () => { setPick(null); setLinkMode(false); setFeedback('') }
  return <section aria-label="接口依赖图" className={`tp-surface ${styles.workspace} ${styles.surface} flex min-h-[30rem] min-w-0 flex-1 border-t border-(--srf-card-border)`}
    onKeyDown={event => {
      if (event.key === 'Escape' && pickerActive) { event.stopPropagation(); cancelLink() }
    }}>
    <InterfaceConfigWorkbench narrow={narrow} open={railOpen} onClose={closeRail}
      scenes={{ scenarios: graph.scenarios, scene, validation: unsavedValidation ?? validation, dirty: dirty || fieldDirty, conflict: editor.conflict,
        onSelect: selectScene, onNew: newScene, onRemove: canEdit ? removeScenario : undefined }}
      pool={{ items, scene, globallyUnassigned, canRemove, onRemove: onRemoveInterface, restoredId: restoredInterfaceId, highlight: locatedInterface,
        onJoin: canEdit && scene ? id => addStep(id) : undefined, onLibrary: canEdit && scene ? openLibrary : undefined }} />
    <div className="relative isolate flex min-w-0 flex-1 flex-col overflow-hidden">
      <CanvasHeading scene={scene} ready={ready} dirty={dirty} fieldDirty={fieldDirty} items={byInterfaceId} onOpenRail={openRail}
        canEdit={canEdit} onAdd={openLibrary} onNew={newScene} identity={identity} canImport={canImport} adopted={Boolean(adopted)}
        currentSource={currentSource} requirementId={requirementId} />
      {stale && <Alert type="warning" showIcon title="候选版本已更新，请放弃旧草稿并在最新版本复核。" />}
      {scene ? <>
        <ApiDependencyCanvas key={scenarioId} scenario={scene} editable={canEdit} selection={selection} picking={pick}
          linkMode={linkMode} inspectorOpen={!narrow && sheetOpen && canInspect} validation={status}
          onToggleLink={() => {
            if (pickerActive) cancelLink()
            else if (select()) { setFeedback(''); setLinkMode(true) }
          }} locate={locate?.scenarioId === scenarioId ? locate : undefined}
          label={label} onSelect={next => {
            if (linkMode && next?.type === 'step') port(next.id, pick ? 'target' : 'source')
            else if (select(next)) {
              setLocate(undefined)
              if (!next) cancelLink()
            }
          }} onPort={port} onConnect={connect} onDelete={remove} onAdd={openLibrary} onMove={setPositions}
          onDropInterface={(id, position) => addStep(id, undefined, position)} />
        {(feedback || pickerActive) && <div role="status" className="border-t border-(--srf-card-border) px-3 py-2 text-xs text-(--srf-text-secondary)">
          {feedback || (pick ? `选择${pick.end === 'source' ? '输出' : '输入'}连接点。` : '选择输出步骤，或从输出端口拖线。')}
        </div>}
        <InspectorDock narrow={narrow} open={sheetOpen && canInspect} onClose={() => { if (leaveFields()) closeSheet() }}>
          {canInspect && <ScenarioInspector scenarioId={scenarioId} scene={scene} selection={selection} members={members} chosenStep={chosenStep}
            gaps={status?.gaps ?? []} stale={stale} canEdit={canEdit} canRemove={canRemove} editor={editor} leaveFields={leaveFields}
            label={label} onDiscardFields={onDiscardFields} onUpdate={update} onRemove={remove} onSelectRelation={id => select({ type: 'edge', id })}
            onReconnect={end => {
              if (!leaveFields()) return
              setFeedback('')
              closeSheet()
              setPick({ end, edgeId: selection!.id, fixedId: end === 'source' ? members![0].toStepId : members![0].fromStepId })
            }} onRemoveInterface={onRemoveInterface} />}
        </InspectorDock>
      </> : <Empty className="my-auto" image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无场景，可添加场景后编排接口。" />}
    </div>
    {overlay && <GraphOverlays overlay={overlay} canEdit={canEdit} projectId={projectId} requirementId={requirementId}
      onClose={() => setOverlay(undefined)} onScenario={addScenario} onInterface={row => addStep(row.interfaceId, row)} />}
  </section>
}

function CanvasHeading({ scene, ready, dirty, fieldDirty, items, onOpenRail, canEdit, onAdd, onNew, identity, canImport, adopted,
  currentSource, requirementId }: {
  scene?: DependencyScenario
  ready: boolean; dirty: boolean; fieldDirty: boolean
  items: ReadonlyMap<string, InterfaceConfigItem>
  onOpenRail?: () => void
  canEdit: boolean
  onAdd: () => void
  onNew?: () => void
  identity?: ScenarioCollectionSource
  adopted: boolean
  canImport: boolean
  currentSource: boolean
  requirementId: string
}) {
  const referenced = new Set(scene?.steps.map(step => step.interfaceId))
  const placed = [...referenced].filter(id => items.has(id)).length
  const status = !scene?.steps.length ? '空场景' : fieldDirty ? '待应用字段' : dirty ? '待保存校验' : ready ? '就绪' : '待核验'
  return <header className="flex flex-wrap items-start justify-between gap-2 p-3">
    <div className="min-w-0">
      <div className={`${matchActionsClass} items-center`}>
        {onOpenRail && <Button size="small" icon={<MenuUnfoldOutlined aria-hidden />} onClick={onOpenRail}>打开工作台</Button>}
        <ApartmentOutlined aria-hidden className="text-(--srf-accent)" />
        <h2 className="m-0 text-base font-semibold [overflow-wrap:anywhere]">{scene?.title ?? '接口依赖图'}</h2>
        {scene && <span className={styles.sceneStatus} data-tone={!scene.steps.length ? 'empty' : ready ? 'ready' : 'pending'}>{status}</span>}
      </div>
      {scene && <p className="m-0 mt-1 text-xs text-(--srf-text-secondary)">
        <b>{scene.steps.length}</b> 步骤 · <b>{groupedRelations(scene.dependencies).size}</b> 连线 · 本场景 <b>{placed}</b> 已编入 / <b>{items.size - placed}</b> 未编入
        {referenced.size > placed && <> · 草稿新增 <b>{referenced.size - placed}</b></>}
      </p>}
    </div>
    <div className={`${matchActionsClass} items-center justify-end`}>
      {identity && <ApiScenarioCollection key={JSON.stringify([currentSource, identity])} {...{ source: identity, currentSource, requirementId, canImport }} />}
      {ready && !adopted && <span className="self-center text-xs text-(--srf-text-secondary)">采用该版本后可生成场景预览。</span>}
      {!scene && onNew && onOpenRail && <Button size="small" icon={<PlusOutlined aria-hidden />} onClick={onNew}>添加场景</Button>}
      {scene && canEdit && <Button size="small" type="primary" icon={<PlusOutlined aria-hidden />} onClick={onAdd}>添加接口</Button>}
    </div>
  </header>
}
