import { useQuery } from '@tanstack/react-query'
import { CANDIDATE_ACTIVE_POLL_INTERVAL } from '@/domain/runs/polling'
import { usePaneActive } from '@/shared/ui/paneActivity'
import type { ExtractionAttempt } from '../api/apiInterfaceMatch.api'
import { generationCandidatesApi } from '../api/generationCandidates.api'
import { interfaceConfigApi, type ConfigExtractionTarget } from '../api/interfaceConfig.api'

const stageName = 'interface_extract'
export const activeExtraction = (status?: ExtractionAttempt['status']) =>
  status === 'pending' || status === 'claimed' || status === 'running'

export function useApiMatchExtraction(requirementId: string, target: ConfigExtractionTarget, open: boolean) {
  const active = usePaneActive()
  const attempt = useQuery({
    queryKey: ['apiMatchExtraction', requirementId, target.attemptId, target.configCandidateId, target.configSnapshotId, target.currentToken],
    enabled: open && active,
    retry: false, refetchOnWindowFocus: true,
    queryFn: ({ signal }) => interfaceConfigApi.extraction(requirementId, target, signal),
    refetchInterval: query => open && active && !query.state.error && activeExtraction(query.state.data?.status)
      ? CANDIDATE_ACTIVE_POLL_INTERVAL : false,
  })
  const candidateId = !attempt.isError && attempt.data?.status === 'success' ? attempt.data.candidateId : null
  const candidate = useQuery({
    queryKey: ['candidateWorkflow', requirementId, 'api', stageName, 'detail', candidateId],
    enabled: open && active && Boolean(candidateId),
    retry: false,
    queryFn: () => generationCandidatesApi.detail(requirementId, 'api', stageName, candidateId!),
  })
  const exactOrigin = !candidate.data?.apiMatchContext && (!candidate.data?.sourceTrace?.some(item => item.stage === 'interface_config')
    || candidate.data.sourceTrace.some(item => item.stage === 'interface_config' && item.candidateId === target.configCandidateId))
  const exactCandidate = !candidate.isError && candidate.data?.candidateId === candidateId &&
    candidate.data?.currentAttemptId === target.attemptId && exactOrigin
    ? candidate.data : undefined
  return { attempt, candidate, exactCandidate }
}
