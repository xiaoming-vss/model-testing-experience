import { request } from '@/shared/api/request'

export type DraftBody = {
  title: string
  module: string
  preconditions: string[]
  steps: { action: string; expected: string }[]
}
export type DraftScope = { requirementId: string; candidateId: string; currentToken?: string; writable: boolean }
export type DraftReceipt = { caseId: string; action: 'apply' | 'keep'; resultSnapshotId: string }
export type Decision = { caseId: string; caseSnapshotId: string; action: DraftReceipt['action']; edited?: DraftBody }

export const reviewKey = (scope?: DraftScope) => ['historyDraftReview', scope?.requirementId, scope?.candidateId]
const path = ({ requirementId, candidateId }: DraftScope) =>
  `/v1/requirements/${encodeURIComponent(requirementId)}/generation/history-drafts/${encodeURIComponent(candidateId)}`

export const historyDraftsApi = {
  decisions: (scope: DraftScope) => request<DraftReceipt[]>(path(scope)),
  decide: (scope: DraftScope, decision: Decision) =>
    request<DraftReceipt>(path(scope), { method: 'POST', body: JSON.stringify({ ...decision, currentToken: scope.currentToken }) }),
}
