import { Background, BackgroundVariant, Handle, Position, ReactFlow, type NodeProps, type ReactFlowInstance } from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import { CheckCircleFilled } from '@ant-design/icons'
import { createContext, forwardRef, useContext, useImperativeHandle, useMemo, useRef, useState } from 'react'
import { saveFlowImage } from '@/shared/utils/flowImage'
import { cx } from '@/shared/utils/cx'
import { useGraphCanvas } from '../hooks/useGraphCanvas'
import { CaseTreeNode } from './CaseTreeNode'
import {
  buildTraceablePointsGraph,
  type TraceableFlowEdge,
  type TraceableFlowNode,
  type TraceableMode,
  type TraceableNodeData,
  type TraceableSelection,
} from '../utils/traceablePointsGraph'
import type { PointDraft, TraceableIssue, TraceablePoint, TraceablePointsModel } from '../utils/traceablePointsModel'
import styles from '../styles/traceable-points.module.css'
import { TraceablePointDetailCard, traceableCardMetaTextClass, type TraceableEvidenceRequest } from './TraceablePointDetailCard'

type GraphActions = {
  blockById: Map<string, Record<string, unknown>>
  sourceById: Map<string, Record<string, unknown>>
  canEditPoints: boolean
  onSelect: (selection: TraceableSelection) => void
  onSceneSelect: (sceneId: string) => void
  onFindPoint: (pointId: string) => void
  onEditPoint: (pointId: string, draft: PointDraft) => void
  onOpenEvidence: (request: TraceableEvidenceRequest) => void
}

const GraphActionsContext = createContext<GraphActions | null>(null)

function useGraphActions() {
  const actions = useContext(GraphActionsContext)
  if (!actions) throw new Error('测试点图谱缺少操作上下文')
  return actions
}

const ISSUE_KIND_LABEL: Record<string, string> = {
  unsupported: '依据不足',
  missing: '遗漏',
  granularity: '粒度过粗',
  classification: '分类问题',
}

function targetKindLabel(kind: 'point' | 'assertion' | 'missing') {
  return kind === 'point' ? '测试点' : kind === 'assertion' ? '断言' : '遗漏项'
}

function TraceableIssueCard({ issue, targetLabel, targetKind, onFindPoint }: {
  issue: TraceableIssue
  targetLabel: string
  targetKind: 'point' | 'assertion' | 'missing'
  onFindPoint: (pointId: string) => void
}) {
  return <article className={styles.issueCard} aria-label="审查问题详情">
    <div className="flex flex-wrap items-center gap-1.5">
      <span className="inline-flex h-[20px] items-center rounded-[4px] border border-app-request-error-border bg-app-danger-surface-soft px-1.5 text-[10.5px] leading-none text-app-request-error-text">{ISSUE_KIND_LABEL[issue.kind] ?? '审查问题'}</span>
      <span className={traceableCardMetaTextClass}>{targetKindLabel(targetKind)} · {targetLabel}</span>
    </div>
    <h3 className="m-0 mt-2 text-[13px] leading-[1.5] font-semibold text-app-surface-text [overflow-wrap:anywhere]">{issue.issue}</h3>
    {issue.suggestion
      ? <div className="mt-2 flex items-start gap-1.5 rounded-[6px] border border-app-surface-border border-l-2 border-l-app-accent bg-app-surface-hover px-2 py-1.5">
        <strong className="shrink-0 text-[10px] text-app-accent">建议</strong>
        <span className="text-[10.5px] leading-[1.55] text-app-surface-text [overflow-wrap:anywhere]">{issue.suggestion}</span>
      </div>
      : <p className="m-0 mt-2 text-[10.5px] text-app-surface-text-muted">暂无修改建议</p>}
    {issue.pointId
      ? <button type="button" className="nodrag mt-2 inline-flex h-6 cursor-pointer items-center rounded-[5px] border border-app-accent-border bg-app-accent-surface px-2 text-[10.5px] text-app-accent" onClick={() => onFindPoint(issue.pointId!)}>查看关联测试点</button>
      : null}
  </article>
}

function TraceableReviewCard({ data }: { data: Extract<TraceableNodeData, { kind: 'review' }> }) {
  const reviewed = data.reviewStatus === 'independent_reviewed'
  const failed = data.reviewStatus === 'independent_review_failed'
  const title = reviewed
    ? '独立审查通过，没有未解决的审查问题'
    : failed
      ? '审查未通过，但没有记录具体问题'
      : '没有未解决的审查问题'
  const copy = reviewed
    ? '当前测试点产物已完成独立审查，未记录阻断、重要或次要审查问题。审查结果仅供人工判断，不会自动修改测试点。'
    : failed
      ? '审查状态为未通过，但产物没有携带具体审查意见，请回到上游确认。'
      : '独立审查尚未进行。审查结果仅供人工判断，不会自动修改测试点。'
  return <article className={styles.reviewCard} aria-label="审查结果">
    <span className={cx(reviewed ? 'text-app-status-approved-text' : 'text-app-status-warning-text')}><CheckCircleFilled className="text-[22px]" aria-hidden /></span>
    <h3 className="m-0 mt-3 text-[14px] leading-[1.45] font-semibold text-app-surface-text">{title}</h3>
    <p className="m-0 mt-2 text-[11px] leading-[1.6] text-app-surface-text-muted">{copy}</p>
    <div className="mt-4 flex flex-wrap gap-x-4 gap-y-1.5 text-[10.5px] text-app-surface-text-muted">
      <span><b className="text-[13px] text-app-surface-text">{data.pointCount}</b> 测试点</span>
      <span><b className="text-[13px] text-app-surface-text">{data.moduleCount}</b> 模块</span>
    </div>
    <div className="mt-3 flex items-center gap-1.5 border-t border-app-surface-border pt-2 text-[10.5px] text-app-surface-text-muted">
      <i className={cx('size-1.5 rounded-full', reviewed ? 'bg-app-status-approved-text' : 'bg-app-status-warning-text')} aria-hidden />
      {data.reviewLabel}
    </div>
  </article>
}

function TreeGraphNode({ data }: { data: Extract<TraceableNodeData, { kind: 'root' | 'module' | 'scene' }> }) {
  const actions = useGraphActions()
  const highlighted = data.kind === 'scene' && data.highlighted
  const title = data.kind === 'root'
    ? `${data.title} · ${data.pointCount} 个测试点`
    : data.kind === 'module'
      ? `${data.title} · ${data.pointCount} 个测试点 · ${data.sceneCount} 个场景`
      : `${data.title} · ${data.pointCount} 个测试点 · ${data.expanded ? '点击收起测试点' : '点击展开测试点'}`
  const activate = () => {
    if (data.kind === 'root') actions.onSelect({ kind: 'overview' })
    else if (data.kind === 'module') actions.onSelect({ kind: 'module', id: data.id })
    else actions.onSceneSelect(data.id)
  }
  return <CaseTreeNode
    kind={data.kind}
    selected={data.selected}
    expanded={data.kind === 'scene' ? data.expanded : undefined}
    onActivate={activate}
    highlighted={highlighted}
    label={data.kind === 'root' ? `全部测试点，${data.pointCount} 个` : data.kind === 'module' ? `模块：${data.title}` : `场景：${data.title}，${data.pointCount} 个测试点`}
    title={title}
  >
    <span className={cx('ai-case-name-tree-node-label', styles.treeLabel)}>{data.title}</span>
  </CaseTreeNode>
}

function PointGraphNode({ point, selected, highlighted }: { point: TraceablePoint; selected: boolean; highlighted: boolean }) {
  const actions = useGraphActions()
  return <>
    <Handle type="target" position={Position.Left} className={styles.handle} />
    <div className={cx(styles.pointWrap, highlighted && styles.treeNodeWrapRelated)}>
      <div
        className={cx('ai-case-name-tree-node point', styles.pointNode, point.derived && styles.pointNodeDerived, selected && 'is-selected')}
        role="button"
        tabIndex={0}
        aria-pressed={selected}
        aria-label={`测试点：${point.title}`}
        title={point.title}
        onClick={(event) => { event.stopPropagation(); actions.onSelect({ kind: 'point', id: point.id }) }}
        onKeyDown={(event) => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); event.stopPropagation(); actions.onSelect({ kind: 'point', id: point.id }) } }}
      >
        <span className={cx('ai-case-name-tree-node-label', styles.pointName)}>{point.title}</span>
        <span className="ml-auto shrink-0 rounded-full bg-app-surface-hover px-1.5 text-xs text-app-surface-text-muted">{point.assertions.length} 断言</span>
      </div>
      {point.derived ? <span className={styles.inferredFlag} title="由材料规则推导">推断</span> : null}
    </div>
    <Handle type="source" position={Position.Right} className={styles.handle} />
  </>
}

function TraceableNode({ data }: NodeProps<TraceableFlowNode>) {
  const actions = useGraphActions()
  if (data.kind === 'root' || data.kind === 'module' || data.kind === 'scene') return <TreeGraphNode data={data} />
  if (data.kind === 'point') return <PointGraphNode point={data.point} selected={data.selected} highlighted={data.highlighted} />
  if (data.kind === 'detail') {
    return <>
      <Handle type="target" position={Position.Left} className={styles.handle} />
      <TraceablePointDetailCard
        point={data.point}
        blockById={actions.blockById}
        sourceById={actions.sourceById}
        canEdit={actions.canEditPoints && Boolean(data.point.rawId)}
        onOpenEvidence={actions.onOpenEvidence}
        onEdit={actions.onEditPoint}
      />
    </>
  }
  if (data.kind === 'review') return <><Handle type="target" position={Position.Left} className={styles.handle} /><TraceableReviewCard data={data} /></>
  return <><Handle type="target" position={Position.Left} className={styles.handle} /><TraceableIssueCard issue={data.issue} targetLabel={data.targetLabel} targetKind={data.targetKind} onFindPoint={actions.onFindPoint} /></>
}

const nodeTypes = { traceable: TraceableNode }

export type TraceablePointsGraphHandle = {
  saveImage: () => Promise<void>
  fitView: () => void
}

type TraceablePointsGraphProps = {
  model: TraceablePointsModel
  mode: TraceableMode
  selection: TraceableSelection
  expandedSceneIds: ReadonlySet<string>
  activeIssue?: TraceableIssue
  rootTitle: string
  canEditPoints?: boolean
  onSelect: (selection: TraceableSelection) => void
  onSceneSelect: (sceneId: string) => void
  onFindPoint: (pointId: string) => void
  onEditPoint: (pointId: string, draft: PointDraft) => void
  onOpenEvidence: (request: TraceableEvidenceRequest) => void
}

export const TraceablePointsGraph = forwardRef<TraceablePointsGraphHandle, TraceablePointsGraphProps>(function TraceablePointsGraph({ model, mode, selection, expandedSceneIds, activeIssue, rootTitle, canEditPoints = false, onSelect, onSceneSelect, onFindPoint, onEditPoint, onOpenEvidence }, ref) {
  const graph = useMemo(() => buildTraceablePointsGraph({
    modules: model.modules,
    rootTitle,
    mode,
    expandedSceneIds,
    selection,
    activeIssue,
    issueCount: model.issues.length,
    totalPoints: model.points.length,
    reviewStatus: model.reviewStatus,
    reviewLabel: model.reviewLabel,
  }), [activeIssue, expandedSceneIds, model, mode, rootTitle, selection])
  const { canvasRef, canvasSize } = useGraphCanvas()
  const flowRef = useRef<ReactFlowInstance<TraceableFlowNode, TraceableFlowEdge> | null>(null)
  const [fitRequest, setFitRequest] = useState<{ mode: TraceableMode; tick: number } | null>(null)

  const defaultViewport = useMemo(() => {
    if (!canvasSize) return undefined
    const fitMode = fitRequest?.mode === mode
    const zoom = fitMode
      ? Math.min(1.05, Math.max(0.3, Math.min(
        (canvasSize.width - 32) / Math.max(graph.stageWidth, 1),
        (canvasSize.height - 32) / Math.max(graph.stageHeight, 1),
      )))
      : Math.min(1.05, Math.max(0.3, (canvasSize.width - 48) / Math.max(graph.stageWidth, 1)))
    return {
      x: Math.max(16, (canvasSize.width - graph.stageWidth * zoom) / 2),
      y: Math.max(16, (canvasSize.height - graph.stageHeight * zoom) / 2),
      zoom,
    }
  }, [canvasSize, fitRequest?.mode, graph.stageHeight, graph.stageWidth, mode])

  const actions = useMemo<GraphActions>(() => ({
    blockById: model.blockById,
    sourceById: model.sourceById,
    canEditPoints,
    onSelect,
    onSceneSelect,
    onFindPoint,
    onEditPoint,
    onOpenEvidence,
  }), [canEditPoints, model.blockById, model.sourceById, onFindPoint, onOpenEvidence, onEditPoint, onSceneSelect, onSelect])

  useImperativeHandle(ref, () => ({
    saveImage: async () => {
      const canvas = canvasRef.current
      const flow = flowRef.current
      if (!canvas || !flow) throw new Error('图谱尚未准备完成')
      await saveFlowImage(canvas, flow.getNodes(), `${rootTitle || '测试点'}-测试点图谱.png`)
    },
    fitView: () => {
      setFitRequest({ mode, tick: Date.now() })
    },
  }), [canvasRef, mode, rootTitle])

  return <GraphActionsContext.Provider value={actions}>
    <div ref={canvasRef} className={styles.canvas}>
      {defaultViewport ? <ReactFlow<TraceableFlowNode, TraceableFlowEdge>
        key={`${mode}-${fitRequest?.tick ?? 0}`}
        nodes={graph.nodes}
        edges={graph.edges}
        nodeTypes={nodeTypes}
        defaultViewport={defaultViewport}
        onInit={(instance) => { flowRef.current = instance }}
        onPaneClick={() => onSelect({ kind: 'overview' })}
        nodesDraggable={false}
        onlyRenderVisibleElements={false}
        nodesConnectable={false}
        elementsSelectable={false}
        deleteKeyCode={null}
        minZoom={0.3}
        maxZoom={1.6}
        panOnScroll
        zoomOnScroll={false}
        zoomActivationKeyCode="Control"
        proOptions={{ hideAttribution: true }}
      >
        <Background variant={BackgroundVariant.Dots} gap={18} size={1} color="var(--app-graph-edge-muted)" />
      </ReactFlow> : null}
    </div>
  </GraphActionsContext.Provider>
})
