import { useQueries } from '@tanstack/react-query'
import { generationCandidatesApi } from '../api/generationCandidates.api'
import type { CandidateChainKind } from '../api/generationCandidates.contract'
import { interfaceConfigApi, INTERFACE_CONFIG_STAGE } from '../api/interfaceConfig.api'

export function sourceKind(stage: string, ownKind: CandidateChainKind): CandidateChainKind {
  if (stage === 'extracting_text') return 'requirement_analysis'
  if (stage === INTERFACE_CONFIG_STAGE) return 'api'
  return ownKind
}

export function useCandidateSources(
  requirementId: string, kind: CandidateChainKind, stages: string[],
  pages: Record<string, number>, pageSize: number, open: boolean,
) {
  return useQueries({
    queries: stages.map(name => {
      const upstream = sourceKind(name, kind)
      const page = pages[name] ?? 1
      return {
        queryKey: ['candidateWorkflow', requirementId, upstream, name, 'sources', page],
        queryFn: async () => {
          if (name === INTERFACE_CONFIG_STAGE) {
            const slot = await interfaceConfigApi.current(requirementId)
            return { slot, list: { items: [], total: 0 }, count: slot.interfaceConfig?.interfaceIds.length ?? 0 }
          }
          const [slot, list] = await Promise.all([
            generationCandidatesApi.current(requirementId, upstream, name),
            generationCandidatesApi.list(requirementId, upstream, name, page, pageSize),
          ])
          return { slot, list, count: undefined }
        },
        enabled: open,
      }
    }),
  })
}
