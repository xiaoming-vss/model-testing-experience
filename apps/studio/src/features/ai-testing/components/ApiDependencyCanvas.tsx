import { PlusOutlined } from '@ant-design/icons'
import { Background, Controls, Handle, MarkerType, Position, ReactFlow, ReactFlowProvider, useReactFlow, type Connection, type Edge, type Node, type NodeChange, type NodeProps, type XYPosition } from '@xyflow/react'
import { useEffect, useRef, useState } from 'react'
import { FlowCanvasCard } from '@/shared/components/FlowCanvasCard'
import type { DependencyScenario } from '../api/apiDependency.contract'
import { groupedRelations, orderedDependencySteps, relationKindLabel } from '../utils/dependencyGraph'
import '@xyflow/react/dist/style.css'
import styles from '../styles/api-dependency-canvas.module.css'

export type GraphSelection = { type: 'step' | 'edge'; id: string }
export type ConnectionPick = { end: 'source' | 'target'; fixedId: string; edgeId?: string }
type NodeDetails = {
  title: string
  caption: string
  badge: string
  selectedPort?: ConnectionPick | null
  editable: boolean
  vertical: boolean
  onPort: (id: string, end: 'source' | 'target') => void
}
type StepNode = Node<NodeDetails, 'step'>
type AddNode = Node<{ onAdd: () => void }, 'add'>
type CanvasNode = StepNode | AddNode
const addId = '__api-dependency-add'

function StepCard({ id, data, selected }: NodeProps<StepNode>) {
  function port(end: 'source' | 'target', side: Position) {
    const output = end === 'source'
    const label = `${data.title} · ${output ? '输出' : '输入'}连接点`
    const allowed = data.selectedPort?.end === end
    const picked = data.selectedPort?.fixedId === id && !allowed
    return <Handle type={end} position={side} isConnectable={data.editable}
      className={allowed || picked ? styles.activePort : ''}
      role={data.editable ? 'button' : undefined} tabIndex={data.editable ? 0 : -1} aria-label={label} title={label}
      aria-pressed={data.editable && output ? picked : undefined}
      onClick={event => {
        event.stopPropagation()
        if (data.editable) data.onPort(id, end)
      }}
      onKeyDown={event => {
        if (!data.editable || !['Enter', ' '].includes(event.key)) return
        event.preventDefault()
        event.stopPropagation()
        data.onPort(id, end)
      }} />
  }
  return <FlowCanvasCard className={selected ? styles.selected : undefined}>
    {port('target', data.vertical ? Position.Top : Position.Left)}
    <div className="flex items-center justify-between gap-1">
      <span className="rounded-sm bg-(--srf-accent-soft) px-1 text-xs text-(--srf-accent)">{data.badge}</span>
    </div>
    <strong className="my-1 block text-sm" title={data.title}>{data.title}</strong>
    <code title={data.caption} className="line-clamp-2 text-xs text-(--srf-text-secondary) [overflow-wrap:anywhere]">{data.caption}</code>
    {port('source', data.vertical ? Position.Bottom : Position.Right)}
  </FlowCanvasCard>
}

function AddCard({ data }: NodeProps<AddNode>) {
  return <button type="button" onClick={data.onAdd}
    className="nodrag flex w-[180px] cursor-pointer items-center justify-center gap-2 rounded-lg border border-dashed border-(--srf-card-border) bg-transparent px-3 py-3 text-(--srf-text-secondary) hover:border-(--srf-accent) hover:text-(--srf-accent)">
    <PlusOutlined aria-hidden />添加接口
  </button>
}

const nodeTypes = { step: StepCard, add: AddCard }
const markerEnd = { type: MarkerType.ArrowClosed, color: 'var(--srf-accent)' }

type Props = {
  scenario: DependencyScenario
  editable: boolean
  selection?: GraphSelection
  locate?: GraphSelection & { nonce: string }
  picking: ConnectionPick | null
  label: (interfaceId: string) => { title: string; caption: string }
  onSelect: (selection?: GraphSelection) => void
  onAdd: () => void
  onPort: NodeDetails['onPort']
  onConnect: (from: string, to: string, previous?: string) => void
  onMove: (positions: Record<string, XYPosition>) => void
  onDelete: (selection: GraphSelection) => void
}

function Flow({ scenario, editable, selection, locate, picking, label, onSelect, onAdd, onPort, onConnect, onMove, onDelete }: Props) {
  const host = useRef<HTMLDivElement>(null)
  const [columns, setColumns] = useState(0)
  const [dragPositions, setDragPositions] = useState<Record<string, XYPosition>>({})
  const flow = useReactFlow<CanvasNode>()
  const count = scenario.steps.length
  useEffect(() => {
    if (!host.current) return
    const observer = new ResizeObserver(([entry]) => {
      const width = entry.contentRect.width
      setColumns(width >= 760 ? 3 : width >= 520 ? 2 : 1)
    })
    observer.observe(host.current)
    return () => observer.disconnect()
  }, [])
  useEffect(() => {
    if (!columns) return
    const frame = requestAnimationFrame(() => { void flow.fitView({ padding: 0.13, maxZoom: 1 }) })
    return () => cancelAnimationFrame(frame)
  }, [columns, count, editable, flow])
  useEffect(() => {
    if (!locate) return
    const edge = locate.type === 'edge' ? flow.getEdge(locate.id) : undefined
    const nodes = edge ? [{ id: edge.source }, { id: edge.target }] : [{ id: locate.id }]
    void flow.fitView({ nodes, padding: 0.2, maxZoom: 1 })
    host.current?.scrollIntoView?.({ block: 'nearest' })
  }, [flow, locate])
  const vertical = columns < 2
  const position = (index: number) => ({ x: (index % Math.max(1, columns)) * 256, y: Math.floor(index / Math.max(1, columns)) * 145 })
  const nodes: CanvasNode[] = orderedDependencySteps(scenario).map((step, index) => {
    const target = step.stepId === scenario.targetStepId
    const api = label(step.interfaceId)
    return {
      id: step.stepId, type: 'step', position: dragPositions[step.stepId] ?? step.position ?? position(index),
      ariaLabel: api.title, selected: selection?.type === 'step' && selection.id === step.stepId,
      data: { ...api, badge: target ? '场景目标' : step.source === 'manual' ? '手动添加' : '自动匹配',
        editable, vertical, onPort, selectedPort: picking },
    }
  })
  if (editable) nodes.push({ id: addId, type: 'add', position: position(count), draggable: false, selectable: false, focusable: false, data: { onAdd } })
  const edges: Edge[] = [...groupedRelations(scenario.dependencies)].map(([id, members]) => {
    const [first] = members
    const kindLabels = [...new Set(members.map(member => relationKindLabel[member.kind]))]
    return { id, source: first.fromStepId, target: first.toStepId, label: kindLabels.join(' · '),
      ariaLabel: kindLabels.join('、'), markerEnd, selected: selection?.type === 'edge' && selection.id === id, reconnectable: editable }
  })
  function onNodesChange(changes: NodeChange<CanvasNode>[]) {
    if (!editable) return
    const moved = Object.fromEntries(changes.flatMap(change => change.type === 'position' && change.position
      ? [[change.id, change.position]] : []))
    if (!Object.keys(moved).length) return
    if (changes.some(change => change.type === 'position' && change.dragging)) setDragPositions(previous => ({ ...previous, ...moved }))
    else { setDragPositions({}); onMove(moved) }
  }
  function connect(connection: Connection, previous?: string) {
    if (editable) onConnect(connection.source, connection.target, previous)
  }
  const mobileHeight = vertical ? Math.max(320, Math.min(920, (nodes.length || 1) * 138)) : undefined
  return <div ref={host} style={{ height: mobileHeight }} className={`relative h-[min(60vh,34rem)] min-h-80 overflow-hidden ${styles.canvas}`} aria-label="依赖画布"
    onKeyDown={event => {
      const target = event.target
      if (target instanceof Element && ['Enter', ' '].includes(event.key)) {
        const id = target.getAttribute('data-id')
        const type = target.matches('.react-flow__node') ? 'step' : target.matches('.react-flow__edge') ? 'edge' : undefined
        if (!id || !type || id === addId) return
        event.preventDefault()
        onSelect({ type, id })
        return
      }
      if (!editable || !selection || !['Delete', 'Backspace'].includes(event.key)) return
      event.preventDefault()
      onDelete(selection)
    }}>
    {columns > 0 && <ReactFlow<CanvasNode, Edge> nodes={nodes} edges={edges} nodeTypes={nodeTypes} fitView fitViewOptions={{ padding: 0.13, maxZoom: 1 }}
      nodesConnectable={editable} nodesDraggable={editable} edgesReconnectable={editable} connectOnClick={false} deleteKeyCode={null}
      onNodesChange={onNodesChange} onConnect={connect} onReconnect={(old, next) => connect(next, old.id)}
      elementsSelectable={false} selectNodesOnDrag={false} onPaneClick={() => onSelect()}
      onNodeClick={(_, node) => { if (node.id !== addId) onSelect({ type: 'step', id: node.id }) }}
      onEdgeClick={(_, edge) => onSelect({ type: 'edge', id: edge.id })}
      minZoom={0.25} maxZoom={2} zoomOnScroll={false}>
      <Background gap={20} color="var(--srf-card-border)" />
      <Controls showInteractive={false} aria-label="画布缩放" />
    </ReactFlow>}
  </div>
}

export function ApiDependencyCanvas(props: Props) {
  return <ReactFlowProvider><Flow {...props} /></ReactFlowProvider>
}
