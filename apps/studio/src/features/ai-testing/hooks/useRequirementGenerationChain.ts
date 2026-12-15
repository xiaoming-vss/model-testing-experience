import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { RUN_HISTORY_POLL_INTERVAL } from '@/domain/runs/polling'
import { generationChainApi, type GenerationChainKind } from '../api/generationChain.api'
import { requirementDesignApi } from '../api/requirementDesign.api'
import { usePersonalLlmChoice } from './usePersonalLlmChoice'

export type PerfTarget = {stage:string;candidateId:string;snapshotId:string;itemId:string}
export type SelectedChainStage = { perfTarget?:PerfTarget; kind: GenerationChainKind; stage: string }

const OVERVIEW_KEY = (requirementId: string) => ['generationChain', requirementId, 'overview'] as const

/** Resolve a stage key to its server-owned display name across every chain. */
export function useGenerationStageLabels(requirementId: string, enabled: boolean) {
  const overview = useQuery({
    queryKey: OVERVIEW_KEY(requirementId),
    queryFn: () => generationChainApi.overview(requirementId),
    enabled,
    refetchOnMount: false,
    refetchOnWindowFocus: false,
  })
  return useMemo(() => {
    const labels: Record<string, string> = {}
    for (const chain of overview.data?.chains ?? []) for (const item of chain.stages) labels[item.stage] = item.label
    return (stage: string) => labels[stage] ?? stage
  }, [overview.data])
}

/** Read the candidate-chain overview and manage the selected stage. */
export function useRequirementGenerationChain({ requirementId, projectId, enabled }: {
  requirementId: string
  projectId: string
  enabled: boolean
}) {
  const client = useQueryClient()
  const [selected, setSelected] = useState<SelectedChainStage>()
  const personalLlm = usePersonalLlmChoice(projectId)
  const overview = useQuery({
    queryKey: OVERVIEW_KEY(requirementId),
    queryFn: () => generationChainApi.overview(requirementId),
    enabled,
    refetchInterval: query => (query.state.data?.chains ?? []).some(chain => chain.active || chain.busy)
      ? 5_000 : RUN_HISTORY_POLL_INTERVAL,
  })
  const detail = useQuery({
    queryKey: ['generationChain', requirementId, selected?.kind, 'detail'],
    queryFn: () => generationChainApi.chain(requirementId, selected!.kind),
    enabled: enabled && Boolean(selected),
    refetchInterval: query => query.state.data?.active || query.state.data?.busy ? 5_000 : RUN_HISTORY_POLL_INTERVAL,
  })
  const chain = detail.data
  const stage = useMemo(() => chain?.stages.find(item => item.stage === selected?.stage), [chain, selected?.stage])
  const refresh = useCallback(() => {
    void client.invalidateQueries({ queryKey: ['generationChain', requirementId] })
  }, [client, requirementId])
  const openStage = useCallback((kind: GenerationChainKind, stageName: string, perfTarget?: PerfTarget) => {
    setSelected({ kind, stage: stageName, perfTarget })
  }, [])
  const clearStage = useCallback(() => setSelected(undefined), [])
  return { overview, detail, chain, stage, selected, refresh, openStage, clearStage, personalLlm }
}

export type GenerationChainWorkspace = ReturnType<typeof useRequirementGenerationChain>


/** Older requirements may lack the two chains normally created with the requirement. */
export function useGenerationInitialization(
  requirementId: string,
  canWrite: boolean,
  overview: GenerationChainWorkspace['overview'],
) {
  const [initializing, setInitializing] = useState(false)
  const [initializationError, setInitializationError] = useState<unknown>()
  const [initializationAttempt, setInitializationAttempt] = useState(0)
  const initializingRef = useRef(false)
  useEffect(() => {
    if (!canWrite || !overview.data || initializingRef.current) return
    const missing = overview.data.chains.filter(item =>
      !item.configured && (item.kind === 'requirement_analysis' || item.kind === 'function' || item.kind === 'perf'))
    if (!missing.length) return
    initializingRef.current = true
    setInitializing(true)
    setInitializationError(undefined)
    void (async () => {
      try {
        for (const item of missing) await requirementDesignApi.configure(requirementId, item.kind, { newConfiguration: false })
        const result = await overview.refetch()
        if (result.error) throw result.error
      } catch (error) {
        setInitializationError(error)
      } finally {
        initializingRef.current = false
        setInitializing(false)
      }
    })()
  // The overview data may update during refetch; retries are initiated explicitly.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [requirementId, canWrite, Boolean(overview.data), initializationAttempt])
  return { initializing, initializationError, retryInitialization: () => setInitializationAttempt(value => value + 1) }
}
