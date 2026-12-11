import { useMemo, useState } from 'react'
import type { InterfaceConfigItem } from '../api/interfaceConfig.api'

const STANDARD_METHODS = ['GET', 'POST', 'PUT', 'PATCH', 'DELETE'] as const

export type CaptureSourceFilter = 'all' | 'automatic' | 'manual'
export type CaptureFilterOption = { value: string; label: string }

export function captureRepositoryLabel(item: InterfaceConfigItem) {
  return item.softwareRepositoryName?.trim() || '未关联仓库'
}

export function captureNormalizedMethod(item: InterfaceConfigItem) {
  return item.method?.trim().toUpperCase() || ''
}

export function useInterfaceCaptureFilters(items: InterfaceConfigItem[], resetKey: string) {
  const [prevResetKey, setPrevResetKey] = useState(resetKey)
  const [sourceFilter, setSourceFilter] = useState<CaptureSourceFilter>('all')
  const [query, setQuery] = useState('')
  const [methodFilter, setMethodFilter] = useState('all')
  const [repositoryFilter, setRepositoryFilter] = useState('all')
  const [expandedIds, setExpandedIds] = useState<Record<string, boolean>>({})

  if (prevResetKey !== resetKey) {
    setPrevResetKey(resetKey)
    setSourceFilter('all')
    setQuery('')
    setMethodFilter('all')
    setRepositoryFilter('all')
    setExpandedIds({})
  }

  const autoCount = useMemo(() => items.filter(item => item.source === 'automatic').length, [items])
  const manualCount = items.length - autoCount
  const methodOptions = useMemo<CaptureFilterOption[]>(() => {
    const seen = new Set<string>(STANDARD_METHODS)
    for (const item of items) {
      const method = captureNormalizedMethod(item)
      if (method) seen.add(method)
    }
    return [{ value: 'all', label: '全部方法' }, ...[...seen].map(value => ({ value, label: value }))]
  }, [items])
  const repositoryOptions = useMemo<CaptureFilterOption[]>(() => {
    const names = [...new Set(items.map(captureRepositoryLabel))].sort((a, b) => a.localeCompare(b, 'zh-CN'))
    return [{ value: 'all', label: '全部仓库' }, ...names.map(value => ({ value, label: value }))]
  }, [items])
  const activeRepositoryFilter = repositoryFilter !== 'all' && !repositoryOptions.some(opt => opt.value === repositoryFilter)
    ? 'all' : repositoryFilter

  const filtered = useMemo(() => {
    const needle = query.trim().toLocaleLowerCase()
    return items.filter(item => {
      if (sourceFilter !== 'all' && item.source !== sourceFilter) return false
      if (methodFilter !== 'all' && captureNormalizedMethod(item) !== methodFilter) return false
      if (activeRepositoryFilter !== 'all' && captureRepositoryLabel(item) !== activeRepositoryFilter) return false
      if (!needle) return true
      return [
        item.name, item.fullPath, item.path, item.method, item.softwareRepositoryName,
        item.matchReason, item.matchEvidence?.locator, item.matchEvidence?.quote, item.interfaceId,
      ].some(field => field?.toLocaleLowerCase().includes(needle))
    })
  }, [items, sourceFilter, methodFilter, activeRepositoryFilter, query])

  const hasFilters = sourceFilter !== 'all' || methodFilter !== 'all' || activeRepositoryFilter !== 'all' || Boolean(query.trim())

  return {
    totalCount: items.length,
    autoCount,
    manualCount,
    sourceFilter,
    setSourceFilter,
    query,
    setQuery,
    methodFilter,
    setMethodFilter,
    methodOptions,
    activeRepositoryFilter,
    setRepositoryFilter,
    repositoryOptions,
    filtered,
    hasFilters,
    expandedIds,
    toggleEvidence: (id: string) => setExpandedIds(prev => ({ ...prev, [id]: !prev[id] })),
    resetFilters: () => { setSourceFilter('all'); setQuery(''); setMethodFilter('all'); setRepositoryFilter('all') },
  }
}

export type InterfaceCaptureFiltersState = ReturnType<typeof useInterfaceCaptureFilters>
