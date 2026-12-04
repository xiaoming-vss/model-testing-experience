import { request } from '@/shared/api/request'
import { checked, fields, id, integer, record } from './apiInterfaceMatch.validation'
import type { CurrentImportRecord } from './generationCandidates.contract'

const ids = (value: unknown): value is string[] => Array.isArray(value) && value.every(id)
const source = fields({
  caseOrderNo: value => integer(value) && value > 0, name: value => value === undefined || id(value), interfaceId: id,
  recordVersion: value => integer(value) && value > 0, actionIds: ids,
})
const gap = fields({ code: id, interfaceKey: id, actionId: id })

export type ApiMatchImportReference = { importId: string; targetId?: string; sourceCandidateId?: string }

function isReceipt(value: unknown, expected: ApiMatchImportReference) {
  if (!record(value) || value.importId !== expected.importId || value.targetType !== 'api_collection' ||
    !id(value.targetId) || (expected.targetId && value.targetId !== expected.targetId) ||
    !ids(value.changedCaseIds) || !integer(value.targetCaseCount) ||
    (value.sourceCandidateId !== undefined && !id(value.sourceCandidateId)) ||
    (expected.sourceCandidateId && value.sourceCandidateId !== expected.sourceCandidateId)) return false
  const changed = new Set(value.changedCaseIds)
  if (changed.size !== value.changedCaseIds.length) return false
  if (value.apiMatchCaseSources !== undefined) {
    if (!id(value.sourceCandidateId) || !record(value.apiMatchCaseSources)) return false
    const entries = Object.entries(value.apiMatchCaseSources)
    if (entries.length !== changed.size || entries.some(([caseId, row]) => !changed.has(caseId) || !source(row))) return false
  }
  return value.apiMatchCoverageGaps === undefined ||
    (Array.isArray(value.apiMatchCoverageGaps) && value.apiMatchCoverageGaps.every(gap))
}

export const apiMatchImport = {
  receipt: async (requirementId: string, entry: ApiMatchImportReference, signal?: AbortSignal) => {
    const url = `/v1/requirements/${encodeURIComponent(requirementId)}/generation/api/stages/generate/imports/${encodeURIComponent(entry.importId)}`
    return checked<CurrentImportRecord>(await request<unknown>(url, { signal }), value => isReceipt(value, entry))
  },
}
