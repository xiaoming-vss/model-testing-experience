import { AppstoreOutlined, LinkOutlined, PlusOutlined } from '@ant-design/icons'
import { Background, Controls, Handle, MarkerType, Position, ReactFlow, ReactFlowProvider, useReactFlow, useStore, type Connection, type Edge, type Node, type NodeChange, type NodeProps, type XYPosition } from '@xyflow/react'
import { Button } from 'antd'
import { useEffect, useRef, useState } from 'react'
import { FlowCanvasCard } from '@/shared/components/FlowCanvasCard'
import { MethodBadge } from '@/shared/components/MethodBadge'
import type { DependencyScenario, DependencyValidation } from '../api/apiDependency.contract'
import { groupedRelations, orderedDependencySteps, relationKindLabel } from '../utils/dependencyGraph'
import { interfacePoolDragType } from './InterfaceConfigSelection'
import '@xyflow/react/dist/style.css'
import styles from '../styles/api-dependency-canvas.module.css'
import workbenchStyles from '../styles/interface-config-workspace.module.css'

export type GraphSelection = { type: 'step' | 'edge'; id: string }
export type ConnectionPick = { end: 'source' | 'target'; fixedId: string; edgeId?: string }
type NodeDetails = {
  title: string
  method?: string | null
  path: string
  fullPath: string
  order: number
  source: 'automatic' | 'manual'
  target: boolean
  pending: boolean
  selectedPort?: ConnectionPick | null
  editable: boolean
  vertical: boolean
  onPort: (id: string, end: 'source' | 'target') => void
}
type StepNode = Node<NodeDetails, 'step'>

function StepCard({ id, data, selected }: NodeProps<StepNode>) {
  const segments = data.path.split('/').filter(Boolean)
  const shortPath = data.path.startsWith('/') && data.path.length > 35 && segments.length > 3 ? `…/${segments.slice(-3).join('/')}` : data.path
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
  return <FlowCanvasCard className={`${styles.stepCard} ${selected ? styles.selected : ''}`}>
    {port('target', data.vertical ? Position.Top : Position.Left)}
    <div className="flex items-center justify-between gap-1">
      {data.method ? <MethodBadge method={data.method} className={workbenchStyles.methodBadge} /> : <span />}
      <span className="font-mono text-xs text-(--srf-text-secondary)" aria-label={`步骤 ${data.order}`}>{String(data.order).padStart(2, '0')}</span>
    </div>
    <strong className="my-1 block truncate text-sm" title={data.title}>{data.title}</strong>
    <code title={data.fullPath} className="line-clamp-2 text-xs break-all text-(--srf-text-secondary)">{shortPath}</code>
    <div className="mt-auto flex flex-wrap items-center gap-x-2 pt-1 text-xs">
      <span className="text-(--srf-text-secondary)">{data.source === 'manual' ? '手动添加' : '自动匹配'}</span>
      {data.target && <span className="text-(--srf-accent)">场景目标</span>}
      {data.pending && <span className={styles.pending}>待核验</span>}
    </div>
    {port('source', data.vertical ? Position.Bottom : Position.Right)}
  </FlowCanvasCard>
}

const nodeTypes = { step: StepCard }
const markerEnd = { type: MarkerType.ArrowClosed, color: 'var(--srf-accent)' }
const canvasLabels = {
  'controls.ariaLabel': '画布缩放', 'controls.zoomIn.ariaLabel': '放大', 'controls.zoomOut.ariaLabel': '缩小',
  'controls.fitView.ariaLabel': '适应画布',
}

type Props = {
  scenario: DependencyScenario
  editable: boolean
  selection?: GraphSelection
  locate?: GraphSelection & { nonce: string }
  picking: ConnectionPick | null
  linkMode: boolean
  inspectorOpen: boolean
  validation?: DependencyValidation['scenarios'][number]
  label: (interfaceId: string) => Pick<NodeDetails, 'title' | 'method' | 'path' | 'fullPath'>
  onSelect: (selection?: GraphSelection) => void
  onAdd: () => void
  onPort: NodeDetails['onPort']
  onConnect: (from: string, to: string, previous?: string) => void
  onMove: (positions: Record<string, XYPosition>) => void
  onDelete: (selection: GraphSelection) => void
  onToggleLink: () => void
  onDropInterface: (id: string, position: XYPosition) => void
}

function CanvasFit({ host, columns, count, locate, inspectorOpen }: {
  host: { current: HTMLDivElement | null }
  columns: number
  count: number
  locate?: Props['locate']
  inspectorOpen: boolean
}) {
  const flow = useReactFlow<StepNode>()
  // Controlled nodes keep measurements in the internal lookup, even when position is the only persisted change.
  const ready = useStore(state => Boolean(state.panZoom) && state.width > 0 && state.height > 0 && count > 0 &&
    state.nodeLookup.size === count && [...state.nodeLookup.values()].every(node => node.measured.width && node.measured.height))
  const layout = `${columns}:${count}`
  const fittedLayout = useRef<string>(undefined)
  const locatedNonce = useRef<string>(undefined)
  useEffect(() => {
    if (!columns || !ready) return
    if (!locate) {
      locatedNonce.current = undefined
      if (fittedLayout.current === layout) return
      fittedLayout.current = layout
      void flow.fitView({ padding: 0.13, maxZoom: 1 })
      return
    }
    if (locatedNonce.current === locate.nonce) return
    locatedNonce.current = locate.nonce
    fittedLayout.current = layout
    const edge = locate.type === 'edge' ? flow.getEdge(locate.id) : undefined
    const nodes = edge ? [{ id: edge.source }, { id: edge.target }] : [{ id: locate.id }]
    const canvas = host.current
    void flow.fitView({ nodes, padding: inspectorOpen ? { left: '18px', right: '56%', y: '48px' } : 0.2, maxZoom: 1 }).then(fitted => {
      if (!fitted || !canvas?.isConnected || locatedNonce.current !== locate.nonce) return
      const target = [...canvas.querySelectorAll<HTMLElement | SVGElement>('.react-flow__node, .react-flow__edge')]
        .find(element => element.dataset.id === locate.id)
      target?.focus({ preventScroll: true })
      canvas.scrollIntoView?.({ block: 'nearest' })
    })
  }, [columns, ready, layout, locate, flow, inspectorOpen, host])
  return null
}

function Flow({ scenario, editable, selection, locate, picking, linkMode, inspectorOpen, validation, label, onSelect, onAdd, onPort, onConnect,
  onMove, onDelete, onToggleLink, onDropInterface }: Props) {
  const host = useRef<HTMLDivElement>(null)
  const [columns, setColumns] = useState(0)
  const [dragPositions, setDragPositions] = useState<Record<string, XYPosition>>({})
  const count = scenario.steps.length
  const flow = useReactFlow<StepNode>()
  useEffect(() => {
    if (!host.current) return
    const observer = new ResizeObserver(([entry]) => {
      const width = entry.contentRect.width
      setColumns(width >= 960 ? 3 : width >= 470 ? 2 : 1)
    })
    observer.observe(host.current)
    return () => observer.disconnect()
  }, [])
  const vertical = columns < 2
  const position = (index: number) => ({ x: (index % Math.max(1, columns)) * 340, y: Math.floor(index / Math.max(1, columns)) * 170 })
  const nodes: StepNode[] = orderedDependencySteps(scenario).map((step, index) => {
    const target = step.stepId === scenario.targetStepId
    const api = label(step.interfaceId)
    return {
      id: step.stepId, type: 'step', position: dragPositions[step.stepId] ?? step.position ?? position(index),
      ariaLabel: api.title, selected: selection?.type === 'step' && selection.id === step.stepId,
      data: { ...api, order: index + 1, source: step.source, target,
        pending: Boolean(validation?.gaps.some(gap => gap.stepId === step.stepId ||
          scenario.dependencies.some(edge => edge.dependencyId === gap.dependencyId && edge.toStepId === step.stepId))),
        editable, vertical, onPort, selectedPort: picking },
    }
  })
  const edges: Edge[] = [...groupedRelations(scenario.dependencies)].map(([id, members]) => {
    const [first] = members
    const kindLabels = [...new Set(members.map(member => relationKindLabel[member.kind]))]
    const pending = members.some(member => (member.kind === 'data' && !member.binding) || (member.kind === 'state' && !member.condition) ||
      validation?.gaps.some(gap => gap.dependencyId === member.dependencyId))
    const color = pending ? 'var(--app-review-warning-selected-text)' : first.kind === 'state' ? 'var(--app-http-method-patch)' : 'var(--srf-accent)'
    const title = [...kindLabels, ...(pending ? ['待核验'] : [])].join(' · ')
    return { id, source: first.fromStepId, target: first.toStepId, type: 'smoothstep', label: title, ariaLabel: title,
      labelStyle: { fill: color }, style: { stroke: color, strokeDasharray: pending ? '5 4' : undefined }, markerEnd: { ...markerEnd, color },
      selected: selection?.type === 'edge' && selection.id === id, reconnectable: editable }
  })
  function onNodesChange(changes: NodeChange<StepNode>[]) {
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
  function organize() {
    onMove(Object.fromEntries(nodes.map((node, index) => [node.id, position(index)])))
    requestAnimationFrame(() => { void flow.fitView({ padding: 0.13, maxZoom: 1 }) })
  }
  return <div ref={host} className={`relative min-h-[24rem] flex-1 overflow-hidden ${styles.canvas}`} aria-label="依赖画布"
    onDragOver={event => {
      if (!editable || !event.dataTransfer.types.includes(interfacePoolDragType)) return
      event.preventDefault()
      event.dataTransfer.dropEffect = 'copy'
    }} onDrop={event => {
      const id = event.dataTransfer.getData(interfacePoolDragType)
      if (!editable || !id) return
      event.preventDefault()
      onDropInterface(id, flow.screenToFlowPosition({ x: event.clientX, y: event.clientY }))
    }}
    onKeyDown={event => {
      const target = event.target
      if (target instanceof Element && ['Enter', ' '].includes(event.key)) {
        const id = target.getAttribute('data-id')
        const type = target.matches('.react-flow__node') ? 'step' : target.matches('.react-flow__edge') ? 'edge' : undefined
        if (!id || !type) return
        event.preventDefault()
        onSelect({ type, id })
        return
      }
      if (!editable || !selection || !['Delete', 'Backspace'].includes(event.key)) return
      event.preventDefault()
      onDelete(selection)
    }}>
    {columns > 0 && <ReactFlow<StepNode, Edge> nodes={nodes} edges={edges} nodeTypes={nodeTypes}
      ariaLabelConfig={canvasLabels}
      nodesConnectable={editable} nodesDraggable={editable} edgesReconnectable={editable} connectOnClick={false} deleteKeyCode={null}
      onNodesChange={onNodesChange} onConnect={connect} onReconnect={(old, next) => connect(next, old.id)}
      elementsSelectable={false} selectNodesOnDrag={false} onPaneClick={() => onSelect()}
      onNodeClick={(_, node) => onSelect({ type: 'step', id: node.id })}
      onEdgeClick={(_, edge) => onSelect({ type: 'edge', id: edge.id })}
      minZoom={0.25} maxZoom={2} zoomOnScroll={false}>
      <CanvasFit host={host} columns={columns} count={count} locate={locate} inspectorOpen={inspectorOpen} />
      <Background gap={20} color="var(--srf-card-border)" />
      <Controls showInteractive={false} aria-label="画布缩放" />
    </ReactFlow>}
    {editable && count > 0 && <div className={`${styles.tools} absolute top-2 right-2 z-[5] flex flex-wrap gap-1 rounded-lg border border-(--srf-card-border) p-1`}>
      <Button type="text" size="small" icon={<AppstoreOutlined aria-hidden />} onClick={organize}>自动整理</Button>
      <Button size="small" type={linkMode || picking ? 'primary' : 'text'} icon={<LinkOutlined aria-hidden />}
        disabled={count < 2} aria-pressed={linkMode || Boolean(picking)} onClick={onToggleLink}>{linkMode || picking ? '取消连线' : '连线'}</Button>
    </div>}
    {!count && <div className="pointer-events-none absolute inset-0 flex items-center justify-center p-4">
      <div className="pointer-events-auto rounded-xl border border-dashed border-(--srf-card-border) bg-(--srf-card) p-4 text-center">
        <strong>此场景还没有调用步骤</strong>
        <p className="m-0 my-2 text-xs text-(--srf-text-secondary)">{editable ? '从接口资源池加入接口，或从接口库选择步骤。' : '此版本可供查看。'}</p>
        {editable && <Button size="small" icon={<PlusOutlined aria-hidden />} onClick={onAdd}>添加首个步骤</Button>}
      </div>
    </div>}
  </div>
}

export function ApiDependencyCanvas(props: Props) {
  return <ReactFlowProvider><Flow {...props} /></ReactFlowProvider>
}
