import { toRecordArray } from '@/shared/utils/value'

type RecordValue = Record<string, unknown>
type Goal = { id: string; expected: string; pointIds: string[]; needsReview?: boolean; reviewReason?: string; exclusionReason?: string }
type Link = { rebind?: boolean; assertionId: string; assertion: string; caseId: string; step: number; stepId?: string; action: string; expected: string; reviewReason?: string }
export type Evidence = Goal & { status: string; evidence: Link[] }
export type CaseDraft = { case_id: string; case_title: string; test_steps: string[]; expected_results: string[]; stepIds?: string[]; sourcePoints?: { stage: string; pointId: string }[] }
type CaseDocument = { cases: CaseDraft[]; acceptanceEvidence?: Evidence[]; reviewIssues?: { caseIds?: string[]; issue: string }[] }

export function pointGoals(artifact: RecordValue): Goal[] {
  return toRecordArray(artifact.acceptanceCriteria) as Goal[]
}

export function changePoint(artifact: RecordValue, id: string, name?: string) {
  const next = structuredClone(artifact)
  const points = toRecordArray(next.testPoints)
  next.reviewStatus = 'self_review_only'
  if (name) {
    const point = points.find(p => p.id === id)
    if (point) { point.name = name; delete point.confirmedCriteria }
  } else {
    next.testPoints = points.filter(p => p.id !== id)
    if (next.reviewIssues) next.reviewIssues = toRecordArray(next.reviewIssues).filter(i => i.targetType !== 'testPoint' || i.targetId !== id)
  }
  for (const goal of pointGoals(next)) {
    if (!goal.pointIds.includes(id)) continue
    if (!name) goal.pointIds = goal.pointIds.filter(key => key !== id)
    if (goal.pointIds.length) {
      goal.needsReview = true
      goal.reviewReason = name ? `关联测试点 ${id} 已修改，请复核判据` : `已解除与 ${id} 的关联，请复核剩余覆盖`
    } else {
      delete goal.needsReview
      delete goal.reviewReason
      goal.exclusionReason = `人工删除测试点 ${id}`
    }
  }
  return JSON.stringify(next, null, 2)
}

export function readCases(content: string) {
  const value: CaseDraft[] | CaseDocument = JSON.parse(content)
  const doc = Array.isArray(value) ? { cases: value } : value
  return { doc, serialize: () => JSON.stringify(value, null, 2) }
}

function renumber(goal: Evidence) {
  goal.evidence.forEach((link, index) => { link.assertionId = `${goal.id}.${index + 1}` })
}

export function removeCase(content: string, index: number) {
  const { doc, serialize } = readCases(content)
  const [removed] = doc.cases.splice(index, 1)
  const id = removed.case_id
  const impact: string[] = []
  if (id) {
    for (const goal of doc.acceptanceEvidence ?? []) {
      if (!goal.evidence.some(link => link.caseId === id)) continue
      goal.evidence = goal.evidence.filter(link => link.caseId !== id)
      renumber(goal)
      impact.push(`${goal.id} · ${goal.expected} · ${goal.evidence.length ? '仅移除此用例的证据' : '将标记为已排除'}`)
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
  for (const goal of doc.acceptanceEvidence ?? []) {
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
        link.reviewReason = '绑定步骤的操作或预期已修改，请复核判据'
        link.action = next.test_steps[pos]
        link.expected = next.expected_results[pos]
      }
      return true
    })
    renumber(goal)
  }
  return serialize()
}

export function rebindStep(content: string, goalId: string, linkIndex: number, caseIndex: number, position: number) {
  const { doc, serialize } = readCases(content)
  const row = doc.cases[caseIndex]
  row.stepIds = stepIds(row)
  const goal = doc.acceptanceEvidence!.find(g => g.id === goalId)!
  const link = goal.evidence[linkIndex]
  goal.evidence[linkIndex] = {
    rebind: true, assertionId: `${goal.id}.${linkIndex + 1}`, assertion: link?.assertion ?? goal.expected,
    caseId: row.case_id, stepId: row.stepIds[position], step: position + 1,
    action: row.test_steps[position], expected: row.expected_results[position],
  }
  if (!goal.needsReview && !goal.evidence.some(item => item.reviewReason)) {
    delete goal.reviewReason
    goal.status = 'mapped'
  }
  return serialize()
}
