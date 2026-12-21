import { useCallback, useMemo, useRef, useState } from 'react'
import { Dropdown, Empty, Modal, type MenuProps } from 'antd'
import {
  CompressOutlined,
  DownOutlined,
  MinusSquareOutlined,
  PlusSquareOutlined,
  WarningOutlined,
} from '@ant-design/icons'
import { ArtifactEvidence, ArtifactEvidenceItem, ArtifactEvidenceMissing, ArtifactRefChips } from '@/shared/components/ArtifactView'
import { cx } from '@/shared/utils/cx'
import { updatePoint } from '../utils/functionalDraft'
import { PointRemoval } from './FunctionalDraftControls'
import { toDisplayText } from '../utils/functionalOutput'
import { buildTraceablePointsModel, TRACEABLE_REF_FIELDS, type PointDraft, type TraceableIssue, type TraceablePoint } from '../utils/traceablePointsModel'
import type { TraceableSelection } from '../utils/traceablePointsGraph'
import type { TraceableEvidenceRequest } from './TraceablePointDetailCard'
import { TraceablePointsGraph, type TraceablePointsGraphHandle } from './TraceablePointsGraph'
import { TraceablePointsExportMenu } from './TraceablePointsExportMenu'
import { GRAPH_TOOL_BUTTON_CLASS, GRAPH_TOOL_BUTTON_STRONG_CLASS } from './graphWorkbenchClasses'
import { MaterialBlockContent } from './RequirementMaterialBlockContent'
import type { MaterialBlock } from './requirementMaterial.types'
import caseArtifactStyles from '../styles/artifact-cases.module.css'

type Props = {
  content: string
  onChange?: (content: string) => void
  materialContent?: string
  rootTitle?: string
  requirementName?: string
}

type Page = 'points' | 'issues'

const PAGE_LABEL: Record<Page, string> = { points: '测试点', issues: '审查' }

function reviewTone(label: string) {
  if (label === '独立审查通过') return 'border-[var(--app-status-approved-border)] bg-[var(--app-status-approved-bg)] text-app-status-approved-text'
  if (label === '独立审查未通过') return 'border-app-request-error-border bg-app-danger-surface-soft text-app-request-error-text'
  return 'border-app-status-warning-border bg-app-status-warning-bg text-app-status-warning-text'
}

const ISSUE_KIND_LABEL: Record<string, string> = {
  unsupported: '依据不足',
  missing: '遗漏',
  granularity: '粒度过粗',
  classification: '分类问题',
}

function issueTargetLabel(issue: TraceableIssue, point?: TraceablePoint) {
  if (point) return point.title
  if (issue.targetType === 'missing' || !issue.targetId) return '遗漏项'
  return '未定位的测试点'
}

function EvidenceItems({ blockIds, blockById, sourceById }: {
  blockIds: string[]
  blockById: Map<string, Record<string, unknown>>
  sourceById: Map<string, Record<string, unknown>>
}) {
  return <>{blockIds.map((id) => {
    const block = blockById.get(id)
    if (!block) return <ArtifactEvidenceMissing key={id}>{id}：未找到对应材料</ArtifactEvidenceMissing>
    const source = sourceById.get(toDisplayText(block.sourceId))
    return <ArtifactEvidenceItem key={id} source={toDisplayText(source?.name) || '来源未找到'} locator={toDisplayText(block.locator)}>
      <MaterialBlockContent block={block as MaterialBlock} />
    </ArtifactEvidenceItem>
  })}</>
}

export function TraceablePointsView({ content, onChange, materialContent, rootTitle = '测试点', requirementName = rootTitle }: Props) {
  const [page, setPage] = useState<Page>('points')
  const [selection, setSelection] = useState<TraceableSelection>({ kind: 'overview' })
  const [expandedScenes, setExpandedScenes] = useState<Set<string>>(() => new Set())
  const [evidence, setEvidence] = useState<TraceableEvidenceRequest | null>(null)
  const graphRef = useRef<TraceablePointsGraphHandle | null>(null)

  const model = useMemo(() => buildTraceablePointsModel(content, materialContent), [content, materialContent])
  const sceneIds = useMemo(() => model?.modules.flatMap(module => module.scenes.map(scene => scene.id)) ?? [], [model])
  const allExpanded = sceneIds.length > 0 && sceneIds.every(id => expandedScenes.has(id))
  const activeIssue = model?.issues.length
    ? (selection.kind === 'issue' ? (model.issues[selection.index] ?? model.issues[0]) : model.issues[0])
    : undefined
  const selectPage = (next: Page) => {
    setPage(next)
    if (next === 'issues') setSelection(model?.issues.length ? { kind: 'issue', index: 0 } : { kind: 'overview' })
    else setSelection({ kind: 'overview' })
  }

  const findPoint = useCallback((pointId: string) => {
    const point = model?.pointById.get(pointId)
    if (!point) return
    setExpandedScenes((current) => new Set(current).add(point.sceneId))
    setPage('points')
    setSelection({ kind: 'point', id: point.id })
  }, [model])

  const selectFromGraph = useCallback((next: TraceableSelection) => {
    if (next.kind === 'point') {
      const point = model?.pointById.get(next.id)
      if (point) setExpandedScenes((current) => new Set(current).add(point.sceneId))
    }
    setSelection(next)
  }, [model])

  const toggleScene = useCallback((sceneId: string) => {
    setExpandedScenes((current) => {
      const next = new Set(current)
      if (next.has(sceneId)) next.delete(sceneId)
      else next.add(sceneId)
      return next
    })
    setSelection({ kind: 'scene', id: sceneId })
  }, [])

  const resetSelection = () => {
    if (page === 'issues' && model?.issues.length) setSelection({ kind: 'issue', index: 0 })
    else setSelection({ kind: 'overview' })
  }

  const toggleAll = () => {
    setExpandedScenes(allExpanded ? new Set() : new Set(sceneIds))
    setSelection({ kind: 'overview' })
  }

  const editPoint = useCallback((pointId: string, draft: PointDraft) => {
    if (!onChange || !model) return
    const point = model.pointById.get(pointId)
    if (!point?.rawId) return
    onChange(updatePoint(model.artifact, point.rawId, draft))
  }, [model, onChange])

  if (!model) {
    return <div className="flex min-h-0 flex-1 items-center justify-center bg-app-surface p-6"><Empty description="测试点格式无效，请重新生成" /></div>
  }

  const selectedPoint = selection.kind === 'point' ? model.pointById.get(selection.id) : undefined
  const selectedModule = selection.kind === 'module' ? model.modules.find(module => module.id === selection.id) : undefined
  const selectedScene = selection.kind === 'scene' ? model.sceneById.get(selection.id) : undefined
  const selectedIssuePoint = activeIssue?.pointId ? model.pointById.get(activeIssue.pointId) : undefined

  const focus = (() => {
    if (page === 'issues') {
      if (!activeIssue) return { label: '没有未解决的审查问题', meta: '审查', count: 0, menu: false }
      const index = selection.kind === 'issue' ? selection.index : 0
      return { label: `${index + 1}/${model.issues.length} · ${issueTargetLabel(activeIssue, selectedIssuePoint)}`, meta: '审查问题', count: model.issues.length, menu: model.issues.length > 0 }
    }
    if (selectedPoint) return { label: selectedPoint.title, meta: '测试点', count: selectedPoint.refCount, menu: false }
    if (selectedScene) return { label: selectedScene.title, meta: '场景', count: selectedScene.points.length, menu: false }
    if (selectedModule) return { label: selectedModule.title, meta: '模块', count: selectedModule.points.length, menu: false }
    return { label: '全部测试点', meta: '模块', count: model.points.length, menu: false }
  })()

  const focusMenuItems: MenuProps['items'] = page === 'issues'
    ? model.issues.map(issue => {
      const point = issue.pointId ? model.pointById.get(issue.pointId) : undefined
      return {
        key: `issue-${issue.index}`,
        label: (
          <div className="flex max-w-[360px] flex-col gap-0.5 py-0.5">
            <span className="flex min-w-0 items-center gap-1.5">
              <span className="shrink-0 rounded-[3px] border border-app-request-error-border px-1 text-[9.5px] text-app-request-error-text">{ISSUE_KIND_LABEL[issue.kind] ?? '审查问题'}</span>
              <span className="truncate text-[10px] text-app-surface-text-muted">{issueTargetLabel(issue, point)}</span>
            </span>
            <span className="line-clamp-2 text-[11px] leading-[1.4] text-app-surface-text">{issue.issue}</span>
          </div>
        ),
      }
    })
    : []

  const focusMenuKeys = page === 'issues' && activeIssue
    ? [`issue-${activeIssue.index}`]
    : []

  const selectFocusMenuItem: MenuProps['onClick'] = ({ key }) => {
    if (key.startsWith('issue-')) {
      const index = Number(key.slice('issue-'.length))
      if (Number.isInteger(index)) setSelection({ kind: 'issue', index })
      return
    }
  }

  const focusChip = (
    <button
      type="button"
      className="pointer-events-auto inline-flex min-w-0 max-w-[min(420px,calc(100vw_-_32px))] cursor-pointer items-center gap-1.5 rounded-[7px] border border-app-surface-border bg-app-surface px-2.5 py-1.5 text-[11px] text-app-surface-text hover:border-app-accent-border"
      title={focus.menu ? '切换审查问题' : '回到总览'}
      aria-haspopup={focus.menu ? 'menu' : undefined}
      onClick={focus.menu ? undefined : resetSelection}
    >
      <span className="shrink-0 font-semibold text-app-accent">{focus.meta}</span>
      <span className="min-w-0 truncate">{focus.label}</span>
      <span className="shrink-0 rounded-[3px] bg-app-surface-hover px-1 font-mono text-[9.5px] text-app-surface-text-muted">{focus.count}</span>
      {focus.menu ? <DownOutlined className="shrink-0 text-[10px] text-app-surface-text-muted" aria-hidden /> : null}
    </button>
  )

  const reviewToneClass = reviewTone(model.reviewLabel)

  return <div className={cx('flex min-h-0 flex-1 flex-col overflow-hidden bg-app-surface', caseArtifactStyles.scope)}>
    <PointRemoval artifact={model.artifact} selected={selectedPoint} onChange={onChange} />
    <div className="relative flex min-h-0 flex-1 overflow-hidden">
      <main className="relative flex min-h-0 min-w-0 flex-1 flex-col" aria-label="测试点图谱">
        <TraceablePointsGraph
          ref={graphRef}
          model={model}
          mode={page}
          selection={selection}
          expandedSceneIds={expandedScenes}
          activeIssue={page === 'issues' ? activeIssue : undefined}
          rootTitle={rootTitle}
          canEditPoints={Boolean(onChange)}
          onSelect={selectFromGraph}
          onSceneSelect={toggleScene}
          onFindPoint={findPoint}
          onEditPoint={editPoint}
          onOpenEvidence={setEvidence}
        />

        <div className="pointer-events-none absolute inset-x-0 top-0 z-10 flex flex-wrap items-center gap-2 p-3">
          <div className="pointer-events-auto flex flex-none items-center gap-0.5 rounded-[7px] border border-app-surface-border bg-app-surface p-0.5" role="tablist" aria-label="测试点视图">
            {(['points', 'issues'] as const).map((key) => {
              const active = page === key
              const count = key === 'points' ? model.points.length : model.issues.length
              const warning = key === 'issues' && count > 0
              return <button
                key={key}
                type="button"
                role="tab"
                aria-selected={active}
                className={cx('inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-[5px] border-0 px-2 text-[11.5px]', active ? 'bg-app-accent-selection text-app-surface-text' : 'bg-transparent text-app-surface-text-muted hover:bg-app-surface-hover hover:text-app-surface-text')}
                onClick={() => selectPage(key)}
              >
                {PAGE_LABEL[key]}
                <span className={cx('inline-grid h-[18px] min-w-[18px] place-items-center rounded-full px-[5px] text-[9.5px] font-semibold', warning ? 'bg-app-status-warning-bg text-app-status-warning-text' : 'bg-app-surface-hover text-app-surface-text-muted')}>{count}</span>
              </button>
            })}
          </div>
          {focus.menu ? (
            <Dropdown
              trigger={['click']}
              placement="bottomLeft"
              menu={{
                items: focusMenuItems,
                onClick: selectFocusMenuItem,
                selectable: true,
                selectedKeys: focusMenuKeys,
                style: { width: 420, maxWidth: 'calc(100vw - 32px)' },
              }}
            >
              {focusChip}
            </Dropdown>
          ) : focusChip}
          <div className="pointer-events-auto ml-auto flex min-w-0 flex-wrap items-center justify-end gap-1.5">
            <span className={cx('inline-flex h-7 flex-none items-center gap-1 rounded-full border px-2 text-[10.5px]', reviewToneClass)} title={model.issues.length ? `${model.issues.length} 个未解决的审查问题` : '没有未解决的审查问题'}>
              <i className="size-1.5 rounded-full bg-current" aria-hidden />
              {model.reviewLabel}
            </span>
            {page === 'points'
              ? <button type="button" className={GRAPH_TOOL_BUTTON_STRONG_CLASS} aria-pressed={allExpanded} onClick={toggleAll}>
                {allExpanded ? <MinusSquareOutlined aria-hidden /> : <PlusSquareOutlined aria-hidden />}
                {allExpanded ? '收起全部' : '全部展开'}
              </button>
              : null}
            <button type="button" className={GRAPH_TOOL_BUTTON_CLASS} title="适应画布" aria-label="适应画布" onClick={() => graphRef.current?.fitView()}><CompressOutlined aria-hidden />适应画布</button>
            <TraceablePointsExportMenu modules={model.modules} requirementName={requirementName} onSaveImage={() => graphRef.current?.saveImage()} />
          </div>
        </div>

        <div className="pointer-events-none absolute bottom-3 left-3 z-10 flex items-center gap-3 rounded-[6px] border border-app-surface-border bg-app-surface px-2.5 py-1.5 text-[10px] text-app-surface-text-muted" aria-label="图例">
          <span className="inline-flex items-center gap-1"><i className="size-1.5 rounded-full bg-[var(--app-graph-edge-primary)]" aria-hidden />模块</span>
          <span className="inline-flex items-center gap-1"><i className="size-1.5 rounded-full bg-[var(--app-graph-edge-reference)]" aria-hidden />场景</span>
        </div>
        <span className="pointer-events-none absolute bottom-3 right-3 z-10 text-[10px] text-app-surface-text-muted">滚轮浏览 · Ctrl + 滚轮缩放</span>
      </main>
    </div>

    <Modal
      open={Boolean(evidence)}
      title={evidence ? <span className="flex flex-col gap-0.5"><span className="text-[10px] font-normal tracking-[0.04em] text-app-surface-text-muted">材料依据</span><span className="text-[13px] font-semibold text-app-surface-text">{evidence.title}</span></span> : null}
      footer={null}
      width={760}
      centered
      destroyOnHidden
      onCancel={() => setEvidence(null)}
      styles={{ body: { maxHeight: '68vh', overflowY: 'auto' } }}
    >
      {evidence ? <div className="flex flex-col gap-4">
        <ArtifactEvidence title="材料依据" count={evidence.blockIds.length}>
          <EvidenceItems blockIds={evidence.blockIds} blockById={model.blockById} sourceById={model.sourceById} />
        </ArtifactEvidence>
        {evidence.refs ? TRACEABLE_REF_FIELDS.filter(item => item.field !== 'materialBlockIds' && evidence.refs?.[item.field].length).map(item => (
          <ArtifactRefChips key={item.field} title={item.label} values={evidence.refs?.[item.field] ?? []} />
        )) : null}
        {evidence.refs?.riskIds.length ? <div className="flex items-start gap-1.5 rounded-[6px] border border-app-status-warning-border bg-app-status-warning-bg px-2 py-1.5 text-[10.5px] leading-[1.5] text-app-surface-text"><WarningOutlined className="mt-px shrink-0 text-app-status-warning-text" aria-hidden />引用只证明关联，不自动证明语义正确。</div> : null}
      </div> : null}
    </Modal>
  </div>
}
