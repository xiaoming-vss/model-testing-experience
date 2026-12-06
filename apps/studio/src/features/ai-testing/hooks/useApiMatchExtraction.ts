import { useQuery } from '@tanstack/react-query'
import { CANDIDATE_ACTIVE_POLL_INTERVAL } from '@/domain/runs/polling'
import { ApiError } from '@/shared/api/request'
import { usePaneActive } from '@/shared/ui/paneActivity'
import { apiInterfaceMatch, type ExtractionAttempt, type ExtractionTarget } from '../api/apiInterfaceMatch.api'
import { generationCandidatesApi } from '../api/generationCandidates.api'
import { interfaceConfigApi, type ConfigExtractionTarget } from '../api/interfaceConfig.api'
import type { GenerationChainStage } from '../api/generationChain.api'

const stageName = 'interface_extract'
export const activeExtraction = (status?: ExtractionAttempt['status']) =>
  status === 'pending' || status === 'claimed' || status === 'running'

async function legacyAttempt(requirementId: string, target: ExtractionTarget, stage: GenerationChainStage | undefined, signal: AbortSignal) {
  const base = { ...target, candidateId: null, errorMessage: '' }
  if (stage?.activeRunId === target.attemptId) return { ...base, status: 'running' } as const
  if (stage?.failureRunId === target.attemptId) return { ...base, status: 'failed' } as const

  // An older control plane can still prove a completed attempt through its scoped candidate pages.
  const pageSize = 20
  for (let page = 1; ; page += 1) {
    signal.throwIfAborted()
    const result = await generationCandidatesApi.list(requirementId, 'api', stageName, page, pageSize)
    const candidate = result.items.find(item => item.currentAttemptId === target.attemptId)
    if (candidate) return { ...base, status: 'success', candidateId: candidate.candidateId } as const
    if (!result.items.length || page * pageSize >= result.total) return null
  }
}

export function useApiMatchExtraction(requirementId: string, target: ExtractionTarget | ConfigExtractionTarget, stage: GenerationChainStage | undefined, open: boolean) {
  const active = usePaneActive()
  const attempt = useQuery({
    queryKey: ['apiMatchExtraction', requirementId, target.confirmationId, target.attemptId,
      target.confirmationId === null ? [target.configCandidateId, target.configSnapshotId, target.currentToken] : null],
    enabled: open && active,
    retry: false, refetchOnWindowFocus: target.confirmationId === null,
    queryFn: async ({ signal }) => {
      if (target.confirmationId === null) return interfaceConfigApi.extraction(requirementId, target, signal)
      try {
        return await apiInterfaceMatch.attempt(requirementId, target, signal)
      } catch (error) {
        if (!(error instanceof ApiError) || error.status !== 404) throw error
        return legacyAttempt(requirementId, target, stage, signal)
      }
    },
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
  const exactOrigin = target.confirmationId === null
    ? !candidate.data?.apiMatchContext && (!candidate.data?.sourceTrace?.some(item => item.stage === 'interface_config')
      || candidate.data.sourceTrace.some(item => item.stage === 'interface_config' && item.candidateId === target.configCandidateId))
    : candidate.data?.apiMatchContext?.confirmationId === target.confirmationId
  const exactCandidate = !candidate.isError && candidate.data?.candidateId === candidateId &&
    candidate.data?.currentAttemptId === target.attemptId && exactOrigin
    ? candidate.data : undefined
  return { attempt, candidate, exactCandidate }
}
