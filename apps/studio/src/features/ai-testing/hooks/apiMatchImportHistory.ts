import { useQuery, type QueryClient } from '@tanstack/react-query'
import type { CurrentImportRecord } from '../api/generationCandidates.contract'

type ImportReference = { importId: string; targetId: string }
const key = (requirementId: string, candidateId: string) => ['apiMatchImportHistory', requirementId, candidateId]

export function storeApiMatchImportRefs(client: QueryClient, requirementId: string, candidateId: string, records: CurrentImportRecord[]) {
  const latest = records.filter(item => item.targetType === 'api_collection' && item.sourceCandidateId === candidateId && item.apiMatchCaseSources)
    .map(({ importId, targetId }) => ({ importId, targetId }))
  if (!latest.length) return
  client.setQueryData<ImportReference[]>(key(requirementId, candidateId), (previous = []) =>
    [...latest, ...previous.filter(old => !latest.some(item => item.importId === old.importId))])
}

export function useApiMatchImportRefs(requirementId: string, candidateId: string) {
  return useQuery<ImportReference[]>({ queryKey: key(requirementId, candidateId), enabled: false, queryFn: () => [],
    gcTime: Infinity }).data ?? []
}
