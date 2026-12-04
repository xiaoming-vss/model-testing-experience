import { request } from '@/shared/api/request'
import { checked, fields, id, integer, record } from './apiInterfaceMatch.validation'
import type { CurrentImportRecord } from './generationCandidates.contract'

const ids = (value: unknown): value is string[] => Array.isArray(value) && value.every(id)
const source = fields({
  caseOrderNo: value => integer(value) && value > 0, name: value => value === undefined || id(value), interfaceId: id,
  recordVersion: value => integer(value) && value > 0, actionIds: ids,
})
const gap = fields({ code: id, interfaceKey: id, actionId: id })

function isReceipt(value: unknown, importId: string, candidateId: string, targetId: string) {
  if (!record(value) || value.importId !== importId || value.targetType !== 'api_collection' ||
    value.targetId !== targetId || !ids(value.changedCaseIds) || !integer(value.targetCaseCount) ||
    (value.sourceCandidateId !== undefined && value.sourceCandidateId !== candidateId)) return false
  if (value.apiMatchCaseSources !== undefined) {
    if (value.sourceCandidateId !== candidateId || !record(value.apiMatchCaseSources)) return false
    const entries = Object.entries(value.apiMatchCaseSources)
    const changed = new Set(value.changedCaseIds)
    if (entries.length !== changed.size || entries.some(([caseId, row]) => !changed.has(caseId) || !source(row))) return false
  }
  return value.apiMatchCoverageGaps === undefined ||
    (Array.isArray(value.apiMatchCoverageGaps) && value.apiMatchCoverageGaps.every(gap))
}

export const apiMatchImport = {
  receipt: async (requirementId: string, candidateId: string, entry: { importId: string; targetId: string }, signal?: AbortSignal) => {
    const url = `/v1/requirements/${encodeURIComponent(requirementId)}/generation/api/stages/generate/imports/${encodeURIComponent(entry.importId)}`
    return checked<CurrentImportRecord>(await request<unknown>(url, { signal }),
      value => isReceipt(value, entry.importId, candidateId, entry.targetId))
  },
}
