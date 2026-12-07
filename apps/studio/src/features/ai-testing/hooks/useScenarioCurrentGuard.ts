import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ApiError } from '@/shared/api/request'
import { configErrorData, type ConfigContinuationIdentity } from '../api/interfaceConfig.api'
import { configCurrentKey, isCurrentConfigSource, useInterfaceConfigCurrent } from './useInterfaceConfig'

const conflictKey = (requirementId: string) => ['interfaceConfig', requirementId, 'scenarioCurrentConflict'] as const

export function useScenarioCurrentConflict(requirementId: string) {
  return useQuery<ConfigContinuationIdentity | null>({
    queryKey: conflictKey(requirementId), queryFn: () => null, enabled: false,
  }).data
}

export function useScenarioCurrentGuard(requirementId: string, source: ConfigContinuationIdentity, requireCurrent: boolean) {
  const client = useQueryClient()
  const current = useInterfaceConfigCurrent(requirementId, false)
  const conflict = useScenarioCurrentConflict(requirementId)
  const key = conflictKey(requirementId)
  const rejects = (entry?: ConfigContinuationIdentity | null) =>
    entry?.candidateId === source.candidateId && entry.contentToken === source.contentToken
  function canSend() {
    return !requireCurrent || !rejects(client.getQueryData(key)) && isCurrentConfigSource(client, requirementId, source)
  }
  const blocked = requireCurrent && (current.fetchStatus !== 'idle' || !current.isSuccess || rejects(conflict) || !canSend())
  function onConflict(error: unknown, close: () => void) {
    if (!requireCurrent || !(error instanceof ApiError) || error.status !== 409 || configErrorData(error)?.reason !== 'concurrent_change') return
    client.setQueryData<ConfigContinuationIdentity>(key, { candidateId: source.candidateId, contentToken: source.contentToken })
    close()
    void client.invalidateQueries({ queryKey: configCurrentKey(requirementId), exact: true })
  }
  return { blocked, canSend, onConflict }
}
