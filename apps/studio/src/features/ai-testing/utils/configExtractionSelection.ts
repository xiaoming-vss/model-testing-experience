import type { ConfigContinuationIdentity } from '../api/interfaceConfig.api'

export function configExtractionSelection(actorId: string | undefined, projectId: string, requirementId: string) {
  const key = `mtx.config-extraction.${JSON.stringify([actorId, projectId, requirementId])}`
  return {
    read(): ConfigContinuationIdentity | undefined {
      if (!actorId) return
      try {
        const stored = window.sessionStorage.getItem(key)
        const value = stored ? JSON.parse(stored) as Partial<ConfigContinuationIdentity> | null : null
        if (typeof value?.candidateId === 'string' && typeof value.contentToken === 'string') {
          return { candidateId: value.candidateId, contentToken: value.contentToken }
        }
      } catch { /* Storage can be unavailable in private contexts. */ }
    },
    remember(identity: ConfigContinuationIdentity) {
      if (!actorId) return
      try {
        // Store the navigation identity only. The server resolves the receipt and permissions on every reopen.
        window.sessionStorage.setItem(key, JSON.stringify({ candidateId: identity.candidateId, contentToken: identity.contentToken }))
      } catch { /* The current navigation still has the exact target. */ }
    },
    clear() {
      try { window.sessionStorage.removeItem(key) } catch { /* Storage can be unavailable. */ }
    },
  }
}
