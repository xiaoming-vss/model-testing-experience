import { toRecord, toRecordArray } from '@/shared/utils/value'
import { draftOf, snapshotOf } from './historicalCaseVerificationView'
import { toDisplayText } from './functionalOutput'

export const changeLabels = { new: '新增', modify: '修改', invalidate: '建议失效', reuse: '复用' }
export const changeTone = {
  new: 'bg-[var(--app-status-approved-bg)] text-app-status-approved-text',
  modify: 'bg-app-accent-surface text-app-accent',
  invalidate: 'bg-app-status-warning-bg text-app-status-warning-text',
  reuse: 'bg-app-surface-hover text-app-surface-text-muted',
}
export type ChangeKind = keyof typeof changeLabels
export const changeKinds = Object.keys(changeLabels) as ChangeKind[]

export function historyRows(value?: Record<string, unknown> | null) {
  const seen = new Set<string>()
  return toRecordArray(value?.historicalCaseFindings).flatMap(finding => {
    const caseId = toDisplayText(finding.caseId)
    const original = snapshotOf(caseId, finding.original)
    const decision = finding.decision
    if (!caseId || !original || seen.has(caseId)
      || (decision !== 'modify' && decision !== 'invalidate' && decision !== 'reuse')) return []
    seen.add(caseId)
    const draft = draftOf(finding.draft)
    const rule = toRecord(finding.rule)
    const steps = draft?.steps ?? original.steps
    return [{
      decision: decision as Exclude<ChangeKind, 'new'>, original, draft,
      previousRule: toDisplayText(rule?.previousRule), currentRule: toDisplayText(rule?.currentRule),
      current: finding.origin === 'current',
      reason: toDisplayText(finding.reason),
      retentionReason: toDisplayText(toRecord(finding.retentionReview)?.reason),
      matches: [...toRecordArray(finding.matchedChecks), ...toRecordArray(value?.jointChecks).flatMap(group =>
        toRecordArray(group.members).filter(row => row.caseId === caseId).map(row => ({
          title: '联合覆盖 · ' + toDisplayText(row.branch) + '。' + toDisplayText(group.execution), steps: row.steps,
        })))].map(check => ({
        title: toDisplayText(check.title),
        steps: Array.isArray(check.steps) ? check.steps.join('、') : '',
      })),
      hint: toDisplayText(finding.modificationHint),
      evidence: toRecordArray(finding.evidence).map(row => (row.kind === 'precondition' ? '前置条件 ' : '步骤 ') + row.position),
      points: toRecordArray(finding.pointRefs).map(row => toDisplayText(row.assertion ?? row.title ?? row.pointId ?? row)),
      raw: {
        priority: finding.priority ?? toRecord(finding.original)?.priority,
        case_module: draft?.module ?? original.module,
        case_title: draft?.title ?? original.title,
        case_type: toDisplayText(finding.caseType) || (finding.origin === 'current' ? '本需求正式用例' : '历史用例'),
        precondition: draft?.preconditions ?? original.preconditions.map(line => line.text),
        test_steps: steps.map(step => step.action),
        expected_results: steps.map(step => step.expected),
      },
    }]
  })
}
