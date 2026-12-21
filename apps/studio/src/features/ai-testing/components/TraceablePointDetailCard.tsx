import { EditOutlined, FileTextOutlined } from '@ant-design/icons'
import { useEffect, useState } from 'react'
import { cx } from '@/shared/utils/cx'
import { PointEditor } from './PointEditor'
import { toDisplayText } from '../utils/functionalOutput'
import type { PointDraft, TraceablePoint, TraceableRefs } from '../utils/traceablePointsModel'
import styles from '../styles/traceable-points.module.css'

export const traceableCardMetaTextClass = 'text-[10.5px] text-app-surface-text-muted'
export const traceableCardLabelClass = 'mb-1.5 block text-[10.5px] text-app-surface-text-muted'

export type TraceableEvidenceRequest = {
  title: string
  blockIds: string[]
  refs?: TraceableRefs
}

function sourceNames(point: TraceablePoint, blockById: Map<string, Record<string, unknown>>, sourceById: Map<string, Record<string, unknown>>) {
  return [...new Set(point.refs.materialBlockIds.map((id) => {
    const block = blockById.get(id)
    const source = block ? sourceById.get(toDisplayText(block.sourceId)) : undefined
    return toDisplayText(source?.name)
  }).filter(Boolean))]
}

const RELATION_GROUPS = [
  { key: 'testObjectIds', label: '对象', tone: 'accent' },
  { key: 'impactAreaIds', label: '范围', tone: 'neutral' },
  { key: 'riskIds', label: '风险', tone: 'warn' },
  { key: 'scopeQuestionIds', label: '待确认', tone: 'neutral' },
  { key: 'materialQuestionIds', label: '材料问题', tone: 'neutral' },
] as const

const CHIP_TONE: Record<'accent' | 'neutral' | 'warn', string> = {
  accent: 'border-app-accent-border bg-app-accent-surface text-app-accent',
  neutral: 'border-app-surface-border bg-app-surface-hover text-app-surface-text',
  warn: 'border-app-status-warning-border bg-app-status-warning-bg text-app-status-warning-text',
}

export function TraceablePointDetailCard({ point, blockById, sourceById, canEdit, onOpenEvidence, onEdit }: {
  point: TraceablePoint
  blockById: Map<string, Record<string, unknown>>
  sourceById: Map<string, Record<string, unknown>>
  canEdit: boolean
  onOpenEvidence: (request: TraceableEvidenceRequest) => void
  onEdit: (pointId: string, draft: PointDraft) => void
}) {
  const [editing, setEditing] = useState(false)
  useEffect(() => setEditing(false), [point])
  const names = sourceNames(point, blockById, sourceById)
  const criteria = point.confirmedCriteria
  const confirmed = [
    ['已确认条件', toDisplayText(criteria?.condition)],
    ['已确认预期', toDisplayText(criteria?.expectedResult)],
  ].filter(([, value]) => value)
  const groups = RELATION_GROUPS
    .map(group => ({ ...group, values: point.refs[group.key] }))
    .filter(group => group.values.length > 0)

  return <article className={cx(styles.pointDetail, 'nowheel', 'nodrag')} aria-label="测试点详情">
    <div className="flex items-center gap-1.5">
      {point.derived ? <span className="inline-flex h-[20px] items-center rounded-[4px] border border-app-status-warning-border bg-app-status-warning-bg px-1.5 text-[10.5px] leading-none text-app-status-warning-text" title="由材料规则推导">推断</span> : null}
      {canEdit && !editing ? <button type="button" className="nodrag ml-auto inline-flex size-6 cursor-pointer items-center justify-center rounded-[5px] border border-transparent bg-transparent text-app-surface-text-muted transition-colors hover:border-app-surface-border hover:bg-app-surface-hover hover:text-app-surface-text" title="编辑测试点" aria-label="编辑测试点" onClick={() => setEditing(true)}><EditOutlined aria-hidden /></button> : null}
    </div>
    {editing && canEdit
      ? <PointEditor point={point} onCancel={() => setEditing(false)} onSave={draft => {
        onEdit(point.id, draft)
        setEditing(false)
      }} />
      : <div className="grid gap-2 text-xs text-app-surface-text [overflow-wrap:anywhere]">
        <h3 className="font-semibold">{point.title}</h3>
        <div><span className={traceableCardMetaTextClass}>入口</span> {point.entry}</div>
        <div><span className={traceableCardMetaTextClass}>前置条件</span> {point.precondition}</div>
        {point.assertions.map((item, index) => <div className={styles.cardSection} key={item.id}>
          <strong>断言 {index + 1}</strong> {item.check}
          {item.exclusionReason && <div className={traceableCardMetaTextClass}>已排除 · {item.exclusionReason}</div>}
          {item.needsReview && <div className="text-app-status-warning-text">待复核 · {item.reviewReason}</div>}
          <button type="button" className="ml-1 cursor-pointer text-app-accent"
            onClick={() => onOpenEvidence({ title: item.check, blockIds: item.materialBlockIds })}>断言依据</button>
        </div>)}
      </div>}
    {confirmed.length > 0 ? <dl className={cx(styles.cardSection, 'mb-0 flex flex-col gap-1.5 text-[12px] leading-[1.45]')}>
      {confirmed.map(([label, value]) => <div key={label}>
        <dt className={traceableCardMetaTextClass}>{label}</dt>
        <dd className="m-0 whitespace-pre-wrap [overflow-wrap:anywhere] text-app-surface-text">{value}</dd>
      </div>)}
    </dl> : null}
    <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-[10.5px] text-app-surface-text-muted">
      <span>材料 <b className="font-semibold text-app-surface-text">{point.refs.materialBlockIds.length}</b></span>
      <span>对象 <b className="font-semibold text-app-surface-text">{point.refs.testObjectIds.length}</b></span>
      <span>影响 <b className="font-semibold text-app-surface-text">{point.refs.impactAreaIds.length}</b></span>
      <span>风险 <b className="font-semibold text-app-surface-text">{point.refs.riskIds.length}</b></span>
    </div>
    <div className={styles.cardSection}>
      <span className={traceableCardLabelClass}>关联依据</span>
      {groups.length
        ? <div className="flex flex-wrap gap-1">
          {groups.flatMap(group => group.values.map(value => <span key={`${group.key}:${value}`} title={value} className={cx('inline-flex h-[21px] max-w-full items-center rounded-[4px] border px-1.5 text-[10.5px]', CHIP_TONE[group.tone])}>{group.label} {value}</span>))}
        </div>
        : <span className={traceableCardMetaTextClass}>暂无关联依据</span>}
    </div>
    <div className={styles.cardSection}>
      <span className={traceableCardLabelClass}>材料依据</span>
      <div className="flex min-w-0 items-center gap-1.5 text-[10.5px] text-app-surface-text">
        <FileTextOutlined className="shrink-0 text-app-surface-text-muted" aria-hidden />
        <span className="min-w-0 flex-1 truncate" title={names.join('、')}>{names.length ? names.join('、') : '材料内容未提供'}</span>
        {point.refs.materialBlockIds.length ? <button type="button" className="nodrag inline-flex h-6 shrink-0 cursor-pointer items-center rounded-[5px] border border-app-accent-border bg-app-accent-surface px-2 text-[10.5px] text-app-accent" onClick={() => onOpenEvidence({ title: point.title, blockIds: point.refs.materialBlockIds, refs: point.refs })}>查看 {point.refs.materialBlockIds.length} 块</button> : null}
      </div>
    </div>
    {point.derived ? <p className="m-0 mt-2 text-[10.5px] leading-[1.5] text-app-surface-text-muted">由材料依据推导，生成用例前建议人工确认前提。</p> : null}
  </article>
}
