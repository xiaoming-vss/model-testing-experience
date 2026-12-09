import type { PerfCaseFormValues } from './perfCaseForm'

export type PerfCaseDraft = {
  yaml: string
  form: PerfCaseFormValues
}

let drafts = new Map<string, PerfCaseDraft>()
const listeners = new Set<() => void>()

export const getPerfDraftSession = () => drafts

export function subscribeToPerfDraftSession(listener: () => void) {
  listeners.add(listener)
  return () => { listeners.delete(listener) }
}

export function clearPerfCaseDrafts() {
  drafts.clear()
  drafts = new Map()
  listeners.forEach(listener => listener())
}
