import { formatTime } from '@/utils/format'
import type { QueryClient, QueryKey } from '@tanstack/react-query'
import type { ListResponse } from '@/shared/api/request'

export type InvalidatableCase = {
  invalidatedAt?: string | null
}

export type CaseInvalidationFilter = 'all' | 'valid' | 'invalid'

export function invalidatedFilterParam(filter: CaseInvalidationFilter): boolean | undefined {
  if (filter === 'valid') return false
  if (filter === 'invalid') return true
  return undefined
}

export function isCaseInvalidated(item: InvalidatableCase): boolean {
  return Boolean(item.invalidatedAt)
}

export function invalidatedAtText(value?: string | null): string {
  return value ? formatTime(value) : ''
}

export function applyConfirmedCaseInvalidation<T extends InvalidatableCase>(
  client: QueryClient,
  queryKey: QueryKey,
  caseIds: string[],
  invalidated: boolean,
  getId: (item: T) => string,
) {
  const affected = new Set(caseIds)
  const invalidatedAt = new Date().toISOString()
  const query = { queryKey, exact: true }
  void client.cancelQueries(query)
  client.setQueryData<ListResponse<T>>(queryKey, current => {
    if (!current) return current
    const items = current.map(item => affected.has(getId(item))
      ? { ...item, invalidatedAt: invalidated ? item.invalidatedAt ?? invalidatedAt : null }
      : item)
    return Object.assign([...items], { items, total: current.total })
  })
  // A successful write is already authoritative for status. The read reconciles server timestamps.
  void client.invalidateQueries(query)
}
