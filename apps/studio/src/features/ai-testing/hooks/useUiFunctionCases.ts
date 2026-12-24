import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { api, listItems, listTotal, type FunctionCaseLibraryItem } from '@/services/api'

async function loadCases(projectId: string, requirementId: string) {
  const cases = new Map<string, FunctionCaseLibraryItem & { caseId: string }>()
  let loaded = 0
  for (let page = 1; ; page++) {
    const response = await api.getProjectFunctionTestCases(projectId, { requirementId, invalidated: false, page, pageSize: 100 })
    const items = listItems(response)
    for (const item of items) {
      if (item.caseId && !item.invalidatedAt && (!item.requirementId || item.requirementId === requirementId)) {
        cases.set(item.caseId, { ...item, caseId: item.caseId })
      }
    }
    loaded += items.length
    if (!items.length || loaded >= listTotal(response)) break
  }
  return [...cases.values()]
}

export function useUiFunctionCases(projectId: string, requirementId: string, enabled = true) {
  const query = useQuery({
    queryKey: ['caseLibraryCases', projectId, 'uiGeneration', requirementId],
    queryFn: () => loadCases(projectId, requirementId),
    enabled,
  })
  const [selection, setSelection] = useState<Set<string>>()
  const cases = query.data ?? []
  const selected = cases.filter(item => !selection || selection.has(item.caseId))
  const ids = selected.map(item => item.caseId)
  function toggle(group: string[], checked: boolean) {
    const next = new Set(ids)
    for (const id of group) {
      if (checked) next.add(id)
      else next.delete(id)
    }
    setSelection(next)
  }
  return { query, cases, selected, ids, toggle, ready: query.isSuccess && Boolean(ids.length) }
}
