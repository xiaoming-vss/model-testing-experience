import { useQuery } from '@tanstack/react-query'
import { generationCandidatesApi } from '../api/generationCandidates.api'
import type { CandidateChainKind } from '../api/generationCandidates.contract'

export function useCandidateDetail(requirementId: string, kind: CandidateChainKind, stage: string,
  detailId: string | null | undefined, open: boolean) {
  return useQuery({
    queryKey: ['candidateWorkflow', requirementId, kind, stage, 'detail', detailId],
    queryFn: () => generationCandidatesApi.detail(requirementId, kind, stage, detailId!),
    enabled: open && Boolean(detailId),
  })
}
