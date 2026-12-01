import type { ZentaoRemoteOption } from '../types'

export type ZentaoRemoteSelectOption = { label: string; value: string }

export function getRemoteOptionId(item: ZentaoRemoteOption) {
  const value = item.id ?? item.remoteResourceId ?? item.code
  return value === undefined || value === null ? '' : String(value)
}

export function getRemoteOptionName(item: ZentaoRemoteOption) {
  const value = item.name ?? item.title ?? item.remoteNameSnapshot ?? item.code ?? getRemoteOptionId(item)
  return value === undefined || value === null ? '-' : String(value)
}

export function mapRemoteOptions(items?: ZentaoRemoteOption[]): ZentaoRemoteSelectOption[] {
  return (items ?? [])
    .map((item) => {
      const value = getRemoteOptionId(item)
      if (!value) return null
      const name = getRemoteOptionName(item)
      return {
        label: `${name}${name !== value ? ` (${value})` : ''}`,
        value,
      }
    })
    .filter(Boolean) as ZentaoRemoteSelectOption[]
}
