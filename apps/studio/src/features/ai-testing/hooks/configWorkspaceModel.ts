import type { QueryClient } from '@tanstack/react-query'
import type { useProjectAccess } from '@/domain/projects/hooks/useProjectAccess'
import type { ExtractionTarget } from '../api/apiInterfaceMatch.api'
import {
  configLegacySource,
  type ConfigContinuation,
  type ConfigContinuationIdentity,
  type ConfigExtractionTarget,
  type ConfigRunBase,
  type InterfaceConfigCandidate,
  type InterfaceConfigCurrent,
  type LegacySourceState,
} from '../api/interfaceConfig.api'
import {
  configCurrentKey,
  isCurrentConfigSource,
  readyConfigCandidate,
  type useInterfaceConfig,
} from './useInterfaceConfig'

export type InterfaceConfigWorkspaceProps = {
  actorId?: string
  projectId: string
  requirementId: string
  open: boolean
  onClose: () => void
  chooseConnection: (options?: { alwaysConfirm?: boolean; signal?: AbortSignal }) => Promise<string>
  onOpenExtraction: (target: ConfigExtractionTarget) => void
  onOpenLegacyExtraction?: (target: ExtractionTarget) => void
  extractionFailureRunId?: string
  onRecordExtraction?: (identity: ConfigContinuationIdentity) => void
  inspectorContainer?: HTMLElement | null
  inspectorActionContainer?: HTMLElement | null
}

export type ConfigSaveSource = Extract<ConfigRunBase, { kind: 'candidate' }>

export function configSaveSource(detail?: InterfaceConfigCandidate): ConfigSaveSource | undefined {
  if (!detail?.currentAttemptId || !detail.candidateToken) return
  return {
    kind: 'candidate',
    candidateId: detail.candidateId,
    expectedAttemptId: detail.currentAttemptId,
    expectedCandidateToken: detail.candidateToken,
  }
}

export function configVersionView({ current, adoption, candidate, candidateId }: ReturnType<typeof useInterfaceConfig>) {
  const expected = adoption.awaitingAdoption
  const slot = expected ? undefined : current.data
  const currentId = expected?.candidateId ?? slot?.candidateId
  const isCurrentView = !candidateId || currentId === candidateId
  const seed = isCurrentView && !slot?.candidateId ? slot?.legacySeed : undefined
  const selected = candidate.data
  return {
    slot, currentId, isCurrentView, seed, selected,
    shownId: isCurrentView ? currentId : candidateId,
    list: isCurrentView ? slot?.interfaceConfig ?? seed?.interfaceConfig : selected?.interfaceConfig,
    awaitingCurrent: isCurrentView && Boolean(expected),
    readError: isCurrentView ? current.error : candidate.error,
  }
}

export function deriveRunBase({ isCurrentView, selected, slot, seed }: ReturnType<typeof configVersionView>): ConfigRunBase | undefined {
  if (!isCurrentView) {
    return selected?.currentAttemptId
      ? { kind: 'candidate', candidateId: selected.candidateId, expectedAttemptId: selected.currentAttemptId, expectedCandidateToken: selected.candidateToken }
      : undefined
  }
  if (slot?.candidateId) return { kind: 'current', expectedCurrentToken: slot.currentToken }
  if (seed) return { kind: 'legacy', legacySource: configLegacySource(seed) }
  if (slot?.legacySourceState === 'ambiguous' || slot?.autoCaptureBlockedReason === 'ambiguous_legacy_source') {
    return undefined
  }
  return slot?.currentToken?.trim() ? { kind: 'current', expectedCurrentToken: slot.currentToken } : undefined
}

export function resolveContinuation(
  isCurrentView: boolean,
  slot: InterfaceConfigCurrent | undefined,
  serverReceipt: ConfigContinuation | null | undefined,
  recentReceipt: ConfigContinuation | undefined,
) {
  const immediateError = serverReceipt && !serverReceipt.attemptId && recentReceipt?.contentToken === serverReceipt.contentToken
    ? recentReceipt.errorMessage : undefined
  const recovered = serverReceipt ? { ...serverReceipt, errorMessage: immediateError ?? serverReceipt.errorMessage } : recentReceipt
  return isCurrentView && recovered?.candidateId === slot?.candidateId && recovered?.contentToken === slot?.currentToken ? recovered : null
}

export function saveSourceIsCurrent(
  client: QueryClient,
  requirementId: string,
  view: ReturnType<typeof configVersionView>,
  source?: ConfigSaveSource,
) {
  const { isCurrentView, shownId, slot } = view
  const current = client.getQueryData<InterfaceConfigCurrent>(configCurrentKey(requirementId))
  if (isCurrentView) {
    if (shownId && slot && !isCurrentConfigSource(client, requirementId, { candidateId: shownId, contentToken: slot.currentToken })) return false
    if (!shownId && current !== slot) return false
  } else if (current?.candidateId === shownId) return false
  if (!source) return true
  const detail = readyConfigCandidate(client, requirementId, source.candidateId)
  return detail?.candidateToken === source.expectedCandidateToken && detail.currentAttemptId === source.expectedAttemptId
}

export function deriveWorkspaceFlags(
  version: ReturnType<typeof configVersionView>,
  state: ReturnType<typeof useInterfaceConfig>,
  can: ReturnType<typeof useProjectAccess>['can'],
  busy: boolean,
) {
  const { slot, isCurrentView, list, selected } = version
  const hasWritePermission = can('write')
  const canWrite = Boolean(slot?.capabilities?.unifiedEnabled) && hasWritePermission
  const canGenerate = Boolean(slot?.capabilities?.unifiedEnabled && slot.capabilities.matchEnabled) && can('execute')
  const canReview = Boolean(slot?.capabilities?.unifiedEnabled) && can('review')
  const legacySourceState: LegacySourceState = slot?.legacySourceState ?? (slot?.legacySeed ? 'unique' : 'none')
  const isAmbiguousLegacy = legacySourceState === 'ambiguous'
  const autoCaptureBlockedReason = slot?.autoCaptureBlockedReason ?? null
  const legacyMatchActive = state.legacyMatchActive
  const captureActive = state.running || legacyMatchActive || Boolean(slot?.active)
  const editable = !isCurrentView && selected?.editable && selected.disposition === 'available'
  const selectionBusy = busy && !state.adoption.awaitingAdoption
  const canChange = canWrite && (isCurrentView || Boolean(selected?.disposition === 'available'))
  const canAdopt = canReview && !isCurrentView && selected?.disposition === 'available' &&
    Boolean(list?.items.length && list.items.every(item => item.availability === 'available'))
  return {
    hasWritePermission, canWrite, canGenerate, canReview, legacySourceState, isAmbiguousLegacy,
    autoCaptureBlockedReason, legacyMatchActive, captureActive, editable, selectionBusy, canChange, canAdopt,
  }
}
