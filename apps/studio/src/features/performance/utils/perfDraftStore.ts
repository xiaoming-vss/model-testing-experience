import type { PerfCaseFormValues } from './perfCaseForm'

export type PerfCaseDraft = {
  yaml: string
  form: PerfCaseFormValues
}

export type PerfCaseWrite = { type: 'save' | 'attach' } | { type: 'remove'; fileId: string }

let drafts = new Map<string, PerfCaseDraft>()
let pendingWrites = new Map<string, PerfCaseWrite>()
const listeners = new Set<() => void>()

export const getPerfDraftSession = () => drafts
export const getPendingPerfCaseWrites = () => pendingWrites

export function subscribeToPerfDraftSession(listener: () => void) {
  listeners.add(listener)
  return () => { listeners.delete(listener) }
}

export function clearPerfCaseDrafts() {
  drafts.clear()
  drafts = new Map()
  pendingWrites = new Map()
  listeners.forEach(listener => listener())
}

export function beginPerfCaseWrite(caseId: string, write: PerfCaseWrite) {
  if (pendingWrites.has(caseId)) return
  pendingWrites = new Map(pendingWrites).set(caseId, write)
  listeners.forEach(listener => listener())
  return () => {
    // A late completion from a cleared session must leave the new session's writes alone.
    if (pendingWrites.get(caseId) !== write) return
    const next = new Map(pendingWrites)
    next.delete(caseId)
    pendingWrites = next
    listeners.forEach(listener => listener())
  }
}
