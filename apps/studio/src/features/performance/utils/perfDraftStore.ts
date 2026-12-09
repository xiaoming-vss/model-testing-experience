import type { PerfCaseFormValues } from './perfCaseForm'

export type PerfCaseDraft = {
  yaml: string
  form: PerfCaseFormValues
}

export type PerfCaseWrite = { type: 'save' | 'attach' } | { type: 'remove'; fileId: string }

let drafts = new Map<string, PerfCaseDraft>()
const currentWrites = new Map<string, PerfCaseWrite>()
const writeLocks = new Map<string, { dispatched: boolean }>()
const listeners = new Set<() => void>()

export const getPerfDraftSession = () => drafts
export const getPerfCaseWrite = (caseId: string) => currentWrites.get(caseId)
export const hasPerfCaseWriteLock = (caseId: string) => writeLocks.has(caseId)

export function subscribeToPerfDraftSession(listener: () => void) {
  listeners.add(listener)
  return () => { listeners.delete(listener) }
}

export function clearPerfCaseDrafts() {
  drafts.clear()
  drafts = new Map()
  currentWrites.clear()
  for (const [caseId, lock] of writeLocks) {
    // 已发出的 PATCH 仍会结算，跨会话只保留写入顺序约束。
    if (!lock.dispatched) writeLocks.delete(caseId)
  }
  listeners.forEach(listener => listener())
}

export function beginPerfCaseWrite(caseId: string, write: PerfCaseWrite) {
  if (writeLocks.has(caseId)) return
  const lock = { dispatched: false }
  writeLocks.set(caseId, lock)
  currentWrites.set(caseId, write)
  listeners.forEach(listener => listener())
  return {
    markDispatched() { lock.dispatched = true },
    release() {
      // 准备阶段失效的写入可能已有新的持有者。
      if (writeLocks.get(caseId) !== lock) return
      writeLocks.delete(caseId)
      currentWrites.delete(caseId)
      listeners.forEach(listener => listener())
    },
  }
}
