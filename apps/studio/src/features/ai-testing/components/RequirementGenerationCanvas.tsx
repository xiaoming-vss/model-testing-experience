import { Background, BackgroundVariant, BaseEdge, getBezierPath, MarkerType, ReactFlow, ReactFlowProvider, useEdgesState, useNodesState, type Edge, type EdgeProps, type ReactFlowInstance } from '@xyflow/react'
import { useCallback, useEffect, useMemo, useRef } from 'react'
import { useThemeStore } from '@/shared/theme/theme.store'
import type { GenerationChain, GenerationChainKind, GenerationChainStage } from '../api/generationChain.api'
import { INTERFACE_CONFIG_STAGE } from '../api/interfaceConfig.api'
import { pulseGenerationNode, subscribeBeam } from '../utils/generationBeam'
import {
  analysisGroupSize, analysisStagePositions, compactGroupHeight, documentPosition, fitCanvasLayout,
  functionGroupHeight, functionStageGap, functionStageInset, historyInputHandle, isStaggered, itemWidth,
  positions, profilePosition, resolveCanvasEdgePath, riskPosition, stageBottom, stageGap, stageInset,
  stageTop, staggeredExtraWidth, staggeredGroupHeight, type CanvasEdgeRoute,
} from '../utils/generationCanvasLayout'
import '@xyflow/react/dist/style.css'
import type { RepositoryProfileHubTab } from './RepositoryProfileHubWorkspace'
import {
  ChainGroup, ProfileCard, RelationsCard, SpecialCard, StageCard,
  type CanvasNode, type CardActions, type GroupAction, type ProfileCardSummary,
} from './RequirementGenerationCanvasNodes'

type CanvasFlowInstance = ReactFlowInstance<CanvasNode, GenerationFlowEdge>

type CanvasProps = {
  canWrite: boolean
  sourceSelected: 'ui' | null
  onSelectSource: (kind: 'ui' | 'api', origin?: HTMLButtonElement) => void
  chains: GenerationChain[]; selected?: { kind: GenerationChainKind; stage: string }; special: 'content' | 'codeRisk' | 'repositoryProfile' | 'relations' | null
  profileHubTab?: RepositoryProfileHubTab
  apiMatchChip?: { label: string; running: boolean }
  /** 仓库画像位于需求分析分组第二行，复用阶段卡片尺寸与状态动画。 */
  profile?: ProfileCardSummary
  /** 功能测试「完整用例」派生出的用例图谱入口；没有可用运行记录时不渲染。 */
  relations?: { active: boolean } & CardActions
  onOpenStage: (kind: GenerationChainKind, stage: GenerationChainStage, origin?: HTMLElement) => void
  onOpenSpecial: (kind: 'content' | 'codeRisk' | 'repositoryProfile' | 'relations', origin?: HTMLElement) => void
  onOpenProfileTab?: (tab: RepositoryProfileHubTab, origin?: HTMLElement) => void
  onInitialize: () => void
}

const nodeTypes = { chainGroup: ChainGroup, stage: StageCard, special: SpecialCard, profile: ProfileCard, relations: RelationsCard }
type EdgeRoute = { route?: CanvasEdgeRoute; optional?: string }
type GenerationFlowEdge = Edge<EdgeRoute & { running: boolean }, 'generationFlow'>
// 320 单位/秒，每秒一束；12 段透明度渐变组成 87 单位的拖尾，沿实际曲线行进。
const beamSegments = Array.from({ length: 12 }, (_, index) => ({
  base: (11 - index) * 7.25,
  opacity: (index / 11) ** 2.2,
}))
const beamHaloOffset = beamSegments[0].base
const downstreamRoutes: Record<'api' | 'ui' | 'perf', { handle: 'right' | 'bottom'; route: CanvasEdgeRoute }> = {
  api: { handle: 'right', route: 'profile-api' },
  ui: { handle: 'bottom', route: 'profile-ui' },
  perf: { handle: 'bottom', route: 'profile-perf' },
}
function FlowEdge(props: EdgeProps<GenerationFlowEdge>) {
  const route = props.data?.route
  const path = (route ? resolveCanvasEdgePath(route, props) : null) ?? getBezierPath(props)[0]
  const beamActive = Boolean(props.data?.running) && !props.data?.optional
  const beamRefs = useRef<Array<SVGPathElement | null>>([])
  const haloRef = useRef<SVGPathElement | null>(null)
  useEffect(() => {
    if (!beamActive) return
    const beam = beamRefs.current[0]
    if (!beam || typeof beam.getTotalLength !== 'function') return
    const distance = beam.getTotalLength()
    if (!distance) return
    const frame = beam.closest<HTMLElement>('.gc-canvas-frame')
    return subscribeBeam({
      frame,
      distance,
      tick: shift => {
        beamRefs.current.forEach((element, index) => {
          if (element) element.style.strokeDashoffset = String(beamSegments[index].base - shift)
        })
        if (haloRef.current) haloRef.current.style.strokeDashoffset = String(beamHaloOffset - shift)
      },
      onArrive: () => pulseGenerationNode(props.target, frame ?? document),
    })
  }, [beamActive, path, props.target])
  return <>
    {props.data?.optional ? <title>可选输入 · {props.data.optional}</title> : null}
    <BaseEdge id={props.id} path={path} markerEnd={props.markerEnd} style={props.data?.optional ? { ...props.style, strokeDasharray: '6 4', opacity: 0.8 } : props.style} className="gc-flow-edge-track" />
    {props.data?.optional ? null : beamActive ? <g className="gc-flow-edge-output" aria-hidden="true">
      <path ref={element => { haloRef.current = element }} d={path} className="gc-flow-beam gc-flow-beam-halo" style={{ strokeDashoffset: beamHaloOffset }} />
      {beamSegments.map((segment, index) => <path key={index} ref={element => { beamRefs.current[index] = element }} d={path} className="gc-flow-beam" style={{ opacity: segment.opacity, strokeDashoffset: segment.base }} />)}
    </g> : <path d={path} className="gc-flow-edge-stream" fill="none" aria-hidden="true" />}
  </>
}
const edgeTypes = { generationFlow: FlowEdge }
const isStaggeredGroup = (node: CanvasNode) => node.type === 'chainGroup' && isStaggered(node.data.kind)
function buildCanvas({ chains, selected, special, profileHubTab, apiMatchChip, profile, relations, canWrite, sourceSelected, onSelectSource, onOpenStage, onOpenSpecial, onOpenProfileTab, onInitialize }: CanvasProps) {
  const nodes: CanvasNode[] = [
    { id: 'document', type: 'special', position: documentPosition, style: { width: 184 }, data: { kind: 'content', active: special === 'content', onOpen: (origin) => onOpenSpecial('content', origin) } },
    { id: 'risk', type: 'special', position: riskPosition, style: { width: 300 }, data: { kind: 'codeRisk', active: special === 'codeRisk', onOpen: (origin) => onOpenSpecial('codeRisk', origin) } },
  ]
  const edges: Edge<EdgeRoute>[] = []
  const materialNodeId = 'requirement_analysis:extracting_text'
  const analysis = chains.find(item => item.kind === 'requirement_analysis' && item.configured)
  const verification = analysis?.stages.find(stage => stage.stage === 'historical_test_case_verification')
  for (const chain of chains) {
    const layout = positions[chain.kind]
    const groupId = `group:${chain.kind}`
    const status = !chain.configured ? '未开始' : chain.pendingCandidateCount ? `${chain.pendingCandidateCount} 个候选待处理` : chain.stages.length > 0 && chain.stages.every(stage => ['approved', 'imported'].includes(stage.state)) ? '已全部采用' : '已配置'
    const profileCard = chain.kind === 'requirement_analysis' && chain.configured ? profile : undefined
    const stages = chain.stages.filter(stage => stage !== verification && (chain.kind !== 'api' || stage.stage !== INTERFACE_CONFIG_STAGE))
    const count = stages.length
    const staggered = isStaggered(chain.kind)
    const groupWidth = chain.kind === 'requirement_analysis'
      ? analysisGroupSize.width
      : Math.max(layout.width, (chain.kind === 'function' ? functionStageInset : stageInset) * 2 + count * itemWidth + Math.max(0, count - 1) * (chain.kind === 'function' ? functionStageGap : stageGap))
        + (staggered ? staggeredExtraWidth : 0)
    const groupHeight = chain.kind === 'requirement_analysis'
      ? analysisGroupSize.height
      : chain.kind === 'function' ? functionGroupHeight : staggered ? staggeredGroupHeight : compactGroupHeight
    const kind = chain.kind
    const onSelect: GroupAction | undefined = kind === 'ui' || kind === 'api' ? origin => onSelectSource(kind, origin) : undefined
    nodes.push({ id: groupId, type: 'chainGroup', position: { x: layout.x, y: layout.y }, style: { width: groupWidth, height: groupHeight }, data: { kind, label: chain.label, status, active: kind === sourceSelected || (kind === 'api' && special === 'repositoryProfile' && profileHubTab === 'match'), matchChipLabel: kind === 'api' ? apiMatchChip?.label : undefined, matchRunning: kind === 'api' ? apiMatchChip?.running : undefined, onSelect, unconfigured: !chain.configured, readOnlyUnconfigured: !canWrite && (kind === 'requirement_analysis' || kind === 'function' || kind === 'perf'), onConfigure: onSelect ?? onInitialize } })
    if (!chain.configured) continue
    stages.forEach((entry, index) => {
      const id = `${chain.kind}:${entry.stage}`
      const position = chain.kind === 'requirement_analysis'
        ? analysisStagePositions[entry.stage] ?? { x: stageInset + index * (itemWidth + stageGap), y: stageTop }
        : staggered ? {
          x: stageInset + index * (groupWidth - stageInset * 2 - itemWidth) / Math.max(1, count - 1),
          y: index % 2 === 1 ? stageBottom : stageTop,
        } : { x: functionStageInset + index * (itemWidth + functionStageGap), y: stageTop }
      nodes.push({ id, type: 'stage', parentId: groupId, extent: 'parent', position, style: { width: itemWidth }, data: { stage: entry, displayOrder: chain.kind === 'api' ? index : undefined, active: !special && selected?.kind === chain.kind && selected.stage === entry.stage, onOpen: (origin) => onOpenStage(chain.kind, entry, origin) } })
      if (chain.kind === 'requirement_analysis') {
        if (entry.upstreamStages.length === 0) {
          edges.push({
            id: `document-to-${entry.stage}`, source: 'document', sourceHandle: 'bottom', target: id,
            data: { route: 'document-branch' },
          })
        }
        for (const upstream of entry.upstreamStages) {
          if (stages.some(stage => stage.stage === upstream)) {
            edges.push({ id: `${chain.kind}:${upstream}:${entry.stage}`, source: `${chain.kind}:${upstream}`, target: id })
          }
        }
      } else if (index > 0) {
        edges.push({ id: `${chain.kind}:${index}`, source: `${chain.kind}:${stages[index - 1].stage}`, target: id })
      }
    })
    if (profileCard && stages.length) {
      const profileIndex = stages.length
      nodes.push({
        id: 'profile', type: 'profile', parentId: groupId, extent: 'parent',
        // 第二行居中偏右，与需求评审并列。
        position: profilePosition,
        style: { width: itemWidth },
        data: {
          ...profileCard, index: String(profileIndex + 1).padStart(2, '0'),
          active: special === 'repositoryProfile',
          onOpen: (origin) => onOpenSpecial('repositoryProfile', origin),
          onOpenTab: onOpenProfileTab,
        },
      })
      if (stages.some(stage => stage.stage === 'extracting_text')) {
        edges.push({ id: 'analysis-to-profile', source: materialNodeId, target: 'profile', targetHandle: 'top', data: { route: 'profile' } })
      }
    }
  }
  const functional = chains.find(item => item.kind === 'function' && item.configured)
  if (verification && nodes.some(node => node.id === 'group:function')) {
    const id = `requirement_analysis:${verification.stage}`
    const upstream = 'requirement_analysis:historical_requirement_relations'
    nodes.push({
      id, type: 'stage', parentId: 'group:function', extent: 'parent',
      position: { x: functionStageInset, y: stageBottom }, style: { width: itemWidth },
      data: {
        stage: verification,
        active: !special && selected?.kind === 'requirement_analysis' && selected.stage === verification.stage,
        onOpen: (origin) => onOpenStage('requirement_analysis', verification, origin),
      },
    })
    if (nodes.some(node => node.id === upstream)) edges.push({ id: 'history-to-verification', source: upstream, target: id })
    if (functional?.stages.some(stage => stage.stage === 'detailed_cases')) {
      edges.push({
        id: 'verification-to-detailed-cases', source: id, target: 'function:detailed_cases',
        targetHandle: historyInputHandle, ariaLabel: '历史用例核验到完整用例的可选输入',
        data: { route: 'history-input', optional: '历史用例核验结果' },
      })
    }
  }
  if (relations && functional) {
    const count = functional.stages.length
    const groupWidth = Math.max(positions.function.width, functionStageInset * 2 + count * itemWidth + Math.max(0, count - 1) * functionStageGap)
    // 作为泳道子节点固定在分组右侧，随分组一起缩放和平移。
    nodes.push({
      id: 'case-relations', type: 'relations', parentId: `group:function`, position: { x: groupWidth + stageGap, y: stageTop }, style: { width: itemWidth },
      data: { index: String(count + 1).padStart(2, '0'), active: relations.active, onOpen: relations.onOpen },
    })
    const lastStage = functional.stages.at(-1)
    if (lastStage) edges.push({ id: 'function-to-relations', source: `function:${lastStage.stage}`, target: 'case-relations' })
  }
  const hasMaterialNode = nodes.some(node => node.id === materialNodeId)
  if (hasMaterialNode && functional?.stages.some(stage => stage.stage === 'requirement_analysis')) {
    edges.push({
      id: 'analysis-to-function', source: materialNodeId, sourceHandle: 'top-source',
      target: 'function:requirement_analysis', data: { route: 'material-function' },
    })
  }
  const profileNode = nodes.some(node => node.id === 'profile')
  if (profileNode || hasMaterialNode) {
    for (const kind of ['api', 'ui', 'perf'] as const) {
      const targetChain = chains.find(item => item.kind === kind)
      if (!targetChain) continue
      const first = targetChain.stages.find(stage => kind !== 'api' || stage.stage !== INTERFACE_CONFIG_STAGE)
      const target = targetChain.configured && first ? `${kind}:${first.stage}` : `group:${kind}`
      // API 走右侧轻拱弧，UI 与性能从底部内外嵌套分流，避开代码风险与 UI 分组边框。
      if (profileNode) {
        const { handle, route } = downstreamRoutes[kind]
        edges.push({ id: `profile-to-${kind}`, source: 'profile', sourceHandle: handle, target, data: { route, optional: kind === 'ui' ? '前端仓库源码' : undefined } })
        continue
      }
      edges.push({ id: `analysis-to-${kind}`, source: materialNodeId, target })
    }
  }
  const runningStages = new Set(chains.filter(item => item.configured).flatMap(item => item.stages
    .filter(entry => entry.state === 'running').map(entry => `${item.kind}:${entry.stage}`)))
  return { nodes, edges: edges.map((edge): GenerationFlowEdge => ({ ...edge, type: 'generationFlow', data: { ...edge.data, running: runningStages.has(edge.source) }, markerEnd: { type: MarkerType.ArrowClosed }, style: { stroke: 'var(--app-accent)', strokeWidth: 1.5, ...edge.style } })) }
}
function CanvasInner(props: CanvasProps) {
  const { chains, selected, special, profileHubTab, apiMatchChip, profile, relations, canWrite, sourceSelected, onSelectSource, onOpenStage, onOpenSpecial, onOpenProfileTab, onInitialize } = props
  const graph = useMemo(() => buildCanvas({ chains, selected, special, profileHubTab, apiMatchChip, profile, relations, canWrite, sourceSelected, onSelectSource, onOpenStage, onOpenSpecial, onOpenProfileTab, onInitialize }), [chains, selected, special, profileHubTab, apiMatchChip, profile, relations, canWrite, sourceSelected, onSelectSource, onOpenStage, onOpenSpecial, onOpenProfileTab, onInitialize])
  const [nodes, setNodes, onNodesChange] = useNodesState<CanvasNode>(graph.nodes)
  const [edges, setEdges, onEdgesChange] = useEdgesState(graph.edges)
  const frameRef = useRef<HTMLDivElement>(null)
  const resolvedTheme = useThemeStore(state => state.resolvedTheme)
  // 首次适配时的横向排版位置；缩放只做一次比例换算，反复适配不会叠加。
  const basePositions = useRef<Map<string, number> | null>(null)
  const resizeObserver = useRef<ResizeObserver | null>(null)
  // 观察器只装一次，回调里读最新值，避免产物刷新后仍用旧的图谱宽度。
  const relationsRef = useRef(relations)
  useEffect(() => { relationsRef.current = relations }, [relations])
  useEffect(() => () => resizeObserver.current?.disconnect(), [])
  const fitCanvas = useCallback((flow: CanvasFlowInstance, size?: { width: number; height: number }) => {
    const width = size?.width ?? frameRef.current?.clientWidth ?? 1650
    const height = size?.height ?? frameRef.current?.clientHeight ?? 1000
    const roots = flow.getNodes().filter(node => !node.parentId)
    if (!roots.length) return
    const base = basePositions.current ?? (basePositions.current = new Map(roots.map(node => [node.id, node.position.x])))
    const fit = fitCanvasLayout({
      width,
      height,
      // 功能测试分组的图谱节点位于分组右侧，缩放时把它的宽度一并计入。
      items: roots.map(node => ({
        id: node.id, x: base.get(node.id) ?? node.position.x, y: node.position.y,
        width: (typeof node.style?.width === 'number' ? node.style.width : node.measured?.width ?? 0)
          + (relationsRef.current && node.id === 'group:function' ? stageGap + itemWidth : 0),
        height: typeof node.style?.height === 'number' ? node.style.height : node.measured?.height ?? 144,
        staggered: isStaggeredGroup(node),
      })),
    })
    setNodes(current => current.map(node => node.parentId ? node : { ...node, position: { ...node.position, x: fit.x.get(node.id) ?? node.position.x } }))
    void flow.setCenter(fit.centerX, fit.centerY, { zoom: fit.zoom })
  }, [setNodes])
  // 窗口缩放或侧栏开合后容器尺寸会变，onInit 只跑一次，旧缩放会把节点挤出画布。
  const observeFrame = useCallback((flow: CanvasFlowInstance) => {
    const frame = frameRef.current
    if (!frame || typeof ResizeObserver === 'undefined') return
    resizeObserver.current?.disconnect()
    let size = { width: frame.clientWidth, height: frame.clientHeight }
    const observer = new ResizeObserver(() => {
      const next = { width: frame.clientWidth, height: frame.clientHeight }
      // 测试环境没有布局，clientWidth 恒为 0；只对真实尺寸变化重新适配。
      if (!next.width || !next.height || (next.width === size.width && next.height === size.height)) return
      size = next
      fitCanvas(flow, next)
    })
    observer.observe(frame)
    resizeObserver.current = observer
  }, [fitCanvas])
  useEffect(() => {
    const frame = frameRef.current
    if (!frame) return
    let visible = true
    const update = () => { frame.dataset.flowVisible = String(visible && !document.hidden) }
    const observer = typeof IntersectionObserver === 'undefined' ? null : new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting
      update()
    })
    observer?.observe(frame)
    document.addEventListener('visibilitychange', update)
    update()
    return () => {
      observer?.disconnect()
      document.removeEventListener('visibilitychange', update)
    }
  }, [])
  useEffect(() => {
    setNodes(current => {
      const previous = new Map(current.map(node => [node.id, node]))
      // 刷新产物数据时保留节点尺寸；丢失 measured 会让 React Flow 隐藏节点，
      // 而阅读期间延迟的 ResizeObserver 通知不一定会在返回后重新触发。
      return graph.nodes.map(node => {
        const prior = previous.get(node.id)
        return { ...node, measured: prior?.measured, position: prior?.parentId === node.parentId ? prior?.position ?? node.position : node.position }
      })
    })
    setEdges(graph.edges)
  }, [graph, setNodes, setEdges])
  return <div ref={frameRef} className="gc-canvas-frame relative flex min-h-0 min-w-0 flex-1 overflow-hidden rounded-[12px] border border-[var(--app-surface-border)] bg-[var(--app-bg)] max-[900.01px]:h-[min(60vh,600px)] max-[900.01px]:min-h-[380px] max-[900.01px]:flex-none" aria-label="需求生成流程"><ReactFlow nodes={nodes} edges={edges} nodeTypes={nodeTypes} edgeTypes={edgeTypes} onNodesChange={onNodesChange} onEdgesChange={onEdgesChange}
    nodesConnectable={false} elementsSelectable={false} deleteKeyCode={null} minZoom={0.3} maxZoom={1.5} onInit={flow => {
      fitCanvas(flow)
      observeFrame(flow)
    }}
    zoomOnDoubleClick={false} zoomOnScroll={false} zoomOnPinch panOnScroll={false} zoomActivationKeyCode="Control" colorMode={resolvedTheme} proOptions={{ hideAttribution: true }}>
    <Background variant={BackgroundVariant.Dots} gap={24} size={2.3} color="var(--graph-grid)" />
  </ReactFlow></div>
}
export function RequirementGenerationCanvas(props: CanvasProps) {
  return <ReactFlowProvider><CanvasInner {...props} /></ReactFlowProvider>
}
