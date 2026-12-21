import { toRecordArray } from '@/shared/utils/value'

import type { PointDraft } from './traceablePointsModel'

type RecordValue = Record<string, unknown>
type Link = { rebind?: boolean; caseId: string; step: number; stepId?: string; action: string; expected: string; reviewReason?: string }
export const evidenceLabels = {
  mapped: '已绑定', historical: '历史复用', excluded: '已排除', pending: '待确认', needs_review: '待复核',
}
export type Evidence = {
  assertionId: string
  pointId: string
  check: string
  status: keyof typeof evidenceLabels
  evidence: Link[]
  reviewReason?: string
  exclusionReason?: string
  historicalCaseId?: string
}
export type CaseDraft = { case_id: string; case_title: string; test_steps: string[]; expected_results: string[]; stepIds?: string[]; sourcePoints?: { stage: string; pointId: string }[] }
type CaseDocument = { cases: CaseDraft[]; assertionEvidence?: Evidence[]; reviewIssues?: { caseIds?: string[]; issue: string }[] }

function editPoints(artifact: RecordValue, id: string, draft?: PointDraft) {
  const next = structuredClone(artifact)
  const points = toRecordArray(next.testPoints)
  const point = points.find(row => row.id === id)
  if (!point) throw new Error('找不到测试点')
  const removed = new Set(toRecordArray(point.assertions).map(item => item.id))
  if (draft) {
    for (const assertion of draft.assertions) removed.delete(assertion.id)
    Object.assign(point, draft, {
      assertions: draft.assertions.map(item => {
        if (!item.exclusionReason) return item
        return { id: item.id, check: item.check, materialBlockIds: item.materialBlockIds, exclusionReason: item.exclusionReason }
      }),
    })
    delete point.confirmedCriteria
  } else {
    next.testPoints = points.filter(row => row !== point)
  }
  next.reviewStatus = 'self_review_only'
  if (next.reviewIssues) next.reviewIssues = toRecordArray(next.reviewIssues).filter(issue =>
    !(issue.targetType === 'testPoint' && !draft && issue.targetId === id)
    && !(issue.targetType === 'assertion' && removed.has(issue.targetId)))
  return JSON.stringify(next, null, 2)
}

export function updatePoint(artifact: RecordValue, id: string, draft: PointDraft) {
  return editPoints(artifact, id, draft)
}

export function deletePoint(artifact: RecordValue, id: string) {
  return editPoints(artifact, id)
}

export function readCases(content: string) {
  const value: CaseDraft[] | CaseDocument = JSON.parse(content)
  const doc = Array.isArray(value) ? { cases: value } : value
  return { doc, serialize: () => JSON.stringify(value, null, 2) }
}

export function removeCase(content: string, index: number) {
  const { doc, serialize } = readCases(content)
  const [removed] = doc.cases.splice(index, 1)
  const id = removed.case_id
  const impact: string[] = []
  if (id) {
    for (const goal of doc.assertionEvidence ?? []) {
      if (!goal.evidence.some(link => link.caseId === id)) continue
      goal.evidence = goal.evidence.filter(link => link.caseId !== id)
      impact.push(`${goal.assertionId} · ${goal.check} · ${goal.evidence.length ? '仅移除此用例的证据' : '将标记为已排除'}`)
      if (!goal.evidence.length) {
        goal.status = 'excluded'
        goal.exclusionReason = `人工删除用例 ${id}`
        delete goal.reviewReason
      }
    }
    if (doc.reviewIssues) doc.reviewIssues = doc.reviewIssues.filter(issue => {
      if (!issue.caseIds?.includes(id)) return true
      impact.push(`移除审核意见 · ${issue.issue}`)
      return false
    })
  }
  return { impact, nextContent: serialize() }
}

export function stepIds(row: CaseDraft) {
  return row.stepIds ?? row.test_steps.map((_, i) => `S${i + 1}`)
}

export function updateCaseDraft(content: string, index: number, patch: RecordValue) {
  const { doc, serialize } = readCases(content)
  const old = doc.cases[index]
  const next = { ...old, ...patch }
  doc.cases[index] = next
  if (!next.stepIds || !patch.stepIds) return serialize()
  const originalIds = stepIds(old)
  for (const goal of doc.assertionEvidence ?? []) {
    goal.evidence = goal.evidence.filter(link => {
      if (link.caseId !== old.case_id) return true
      link.stepId ??= originalIds[link.step - 1]
      const pos = next.stepIds!.indexOf(link.stepId)
      if (pos < 0) {
        goal.status = 'needs_review'
        goal.reviewReason = '原绑定步骤已删除，请重新绑定步骤'
        return false
      }
      link.step = pos + 1
      if (link.action !== next.test_steps[pos] || link.expected !== next.expected_results[pos]) {
        goal.status = 'needs_review'
        delete link.rebind
        link.reviewReason = '绑定步骤的操作或预期已修改，请复核断言'
        link.action = next.test_steps[pos]
        link.expected = next.expected_results[pos]
      }
      return true
    })
  }
  return serialize()
}

export function rebindStep(content: string, assertionId: string, linkIndex: number, caseIndex: number, position: number) {
  const { doc, serialize } = readCases(content)
  const row = doc.cases[caseIndex]
  row.stepIds = stepIds(row)
  const goal = doc.assertionEvidence!.find(g => g.assertionId === assertionId)!
  goal.evidence[linkIndex] = {
    rebind: true,
    caseId: row.case_id, stepId: row.stepIds[position], step: position + 1,
    action: row.test_steps[position], expected: row.expected_results[position],
  }
  if (!goal.evidence.some(item => item.reviewReason)) {
    delete goal.reviewReason
    goal.status = 'mapped'
  }
  return serialize()
}
