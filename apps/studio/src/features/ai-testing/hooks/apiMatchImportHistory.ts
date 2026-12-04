import { useQuery, type QueryClient } from '@tanstack/react-query'
import type { ApiMatchImportReference } from '../api/apiMatchImport.api'
import type { CurrentImportRecord } from '../api/generationCandidates.contract'

const key = (requirementId: string) => ['apiMatchImportHistory', requirementId]

export function rememberApiMatchImportRefs(client: QueryClient, requirementId: string, records: CurrentImportRecord[]) {
  const latest = records.filter(item => item.targetType === 'api_collection')
    .map(({ importId, targetId, sourceCandidateId }) => ({ importId, targetId, sourceCandidateId }))
  if (!latest.length) return
  client.setQueryData<ApiMatchImportReference[]>(key(requirementId), (previous = []) =>
    [...latest, ...previous.filter(old => !latest.some(item => item.importId === old.importId))])
}

export function useApiMatchImportRefs(requirementId: string) {
  return useQuery<ApiMatchImportReference[]>({ queryKey: key(requirementId), enabled: false, queryFn: () => [],
    gcTime: Infinity }).data ?? []
}
