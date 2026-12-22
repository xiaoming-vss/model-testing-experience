import { normalizeInstanceUrl } from '@/shared/utils/normalizeInstanceUrl'

export function personalConnectionForInstance<T extends { connectionId: string; baseUrl: string; status: string }>(connections: T[], instance: string, selected?: string) {
  const normalized = normalizeInstanceUrl(instance)
  if (!normalized) return undefined
  const candidates = connections.filter(c => c.status === 'active' && normalizeInstanceUrl(c.baseUrl) === normalized)
  return selected ? candidates.find(c => c.connectionId === selected) : candidates.length === 1 ? candidates[0] : undefined
}
