import { CoverageAudit } from './CoverageAudit'
import { Button, Modal, Radio, Tag } from 'antd'
import { statCardLabelClass } from '@/shared/utils/surfaceClasses'
import { changeLabels, reviewSummary, type ChangeKind, type ReviewAction } from '../utils/functionChanges'
import type { GeneratedCaseEntry } from '../utils/generatedCasesModel'
import type { FunctionReview } from '../api/generationCandidates.contract'
import { DraftFields } from './HistoricalCaseVerificationView/RevisionDraft'

function ReviewButtons({ entries, onReview, scope }: {
  entries: GeneratedCaseEntry[]; onReview: ReviewAction; scope: string
}) {
  const keys = entries.map(entry => entry.reviewKey)
  return <div className="flex flex-wrap items-center gap-2">
    <span className={statCardLabelClass}>{scope} · {keys.length} 条</span>
    <Button size="small" disabled={!keys.length} onClick={() => onReview(keys, 'reject')}>拒绝</Button>
    <Button size="small" type="primary" disabled={!keys.length} onClick={() => onReview(keys, 'confirm')}>确认</Button>
  </div>
}

export function ChangeToolbar({ content, entries, filter, select, scope, review, onReview, active, targets }: {
  content: string; entries: GeneratedCaseEntry[]; filter: ChangeKind | 'all'; select: (kind: ChangeKind | 'all') => void
  scope: string; active?: GeneratedCaseEntry; review?: FunctionReview; onReview?: ReviewAction; targets: GeneratedCaseEntry[]
}) {
  const options = (Object.keys(changeLabels) as ChangeKind[]).map(value => {
    const count = entries.filter(entry => entry.changeType === value).length
    return { value, label: changeLabels[value] + ' ' + count, disabled: !count }
  })
  const summary = reviewSummary(entries, review ?? {})
  return <div className="flex flex-wrap items-center gap-3 border-b border-app-surface-border px-4 py-2">
    <Radio.Group size="small" optionType="button" value={filter} onChange={event => select(event.target.value)}
      options={[{ label: '全部 ' + entries.length, value: 'all' }, ...options]} />
    {review && <span className={statCardLabelClass}>
      {entries.some(entry => entry.status === '待审核' || entry.status === '已确认') ? '待审核 ' + summary.pending + ' · 已确认 ' : '已入库 '}{summary.confirmed.length} · 已拒绝 {summary.rejected.length}
    </span>}
    <CoverageAudit content={content} review={review} />
    {onReview && <div className="ml-auto" title="审核选择在当前页面暂存，确认导入后保存。批量操作仅处理待审核项。">
      <ReviewButtons entries={active ? [active] : targets.filter(entry => !review?.[entry.reviewKey])} onReview={onReview}
        scope={active ? '当前用例' : scope + '待审核'} />
    </div>}
  </div>
}

export function HistoryChangeDetail({ entry, content, onChange, onReview, close }: {
  entry: GeneratedCaseEntry; content: string; onChange?: (value: string) => void; onReview?: ReviewAction; close: () => void
}) {
  const finding = entry.finding
  if (!finding) return null
  const { original, draft } = finding
  return <Modal open title={<><Tag color={draft ? 'blue' : entry.changeType === 'invalidate' ? 'orange' : 'green'}>{changeLabels[entry.changeType]}</Tag>
    {entry.testCase.displayName}</>} onCancel={close} width="min(960px, calc(100vw - 32px))" centered
    styles={{ body: { maxHeight: 'calc(100vh - 210px)', overflowY: 'auto' } }}
    footer={onReview ? <ReviewButtons entries={[entry]} scope={entry.status ?? '当前用例'}
      onReview={(keys, action) => { onReview(keys, action); close() }} /> : null}>
    <div className="flex flex-col gap-3 py-2 text-sm text-app-surface-text">
      <div className="break-all text-xs text-app-surface-text-muted">{finding.current ? '本需求正式库' : '历史需求'} · {original.module} · 原用例 {original.caseId} · 原测试集 {original.suiteId}</div>
      <details open={!draft} className="space-y-2 rounded-lg bg-app-surface-hover p-3">
        <summary className="cursor-pointer font-medium text-app-accent">核验依据与关联规则{finding.evidence.length > 0 && ' · ' + finding.evidence.join('、')}</summary>
        {finding.previousRule && <p>原规则 · {finding.previousRule}</p>}
        {finding.currentRule && <p>现规则 · {finding.currentRule}</p>}
        <p>{finding.reason}</p>
        {finding.retentionReason && <p>失效复核 · {finding.retentionReason}</p>}
        {finding.hint && <p>{finding.hint}</p>}
        {finding.matches.map((match, i) => <p key={i}>承接检查 · {match.title}（步骤 {match.steps}）</p>)}
        {finding.points.length > 0 && <p>关联测试点 · {finding.points.join('、')}</p>}
      </details>
      {draft ? <DraftFields original={original} value={draft} change={onChange && (value => {
        const next = JSON.parse(content)
        next.historicalCaseFindings = next.historicalCaseFindings.map((row: { caseId: string }) =>
          row.caseId === original.caseId ? { ...row, draft: { ...value, caseId: original.caseId } } : row)
        onChange(JSON.stringify(next, null, 2))
      })} /> : <>
        <p className="font-semibold">{entry.changeType === 'invalidate' ? '确认入库后标记失效，保留执行记录。' : '仅关联原用例，保留原文。'}</p>
        {original.preconditions.map(row => <div key={row.position}>前置条件 {row.position} · {row.text}</div>)}
        {original.steps.map(row => <div key={row.position} className="border-t border-app-surface-border pt-2">
          <p>步骤 {row.position} · {row.action}</p><p>预期 · {row.expected}</p>
        </div>)}
      </>}
    </div>
  </Modal>
}
