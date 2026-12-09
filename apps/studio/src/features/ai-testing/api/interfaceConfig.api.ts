import { ApiError, request } from '@/shared/api/request'
import { generationCandidatesApi } from './generationCandidates.api'
import type { AdoptionCheck, CandidateAdoptBody, CandidateDetail, CandidateList, CandidateRunResult, CandidateSummary, CurrentSourceSelection, CurrentStage } from './generationCandidates.contract'
import { checked, isExtractionAttempt, record } from './apiInterfaceMatch.validation'
import type { ExtractionAttempt } from './apiInterfaceMatch.api'
import type { DependencyGraph, DependencyValidation, ScenarioCollectionPreview, ScenarioCollectionSource, ScenarioImportReceipt } from './apiDependency.contract'

export const INTERFACE_CONFIG_STAGE = 'interface_config'
export const INTERFACE_CONFIG_LABEL = '接口配置'

export function interfaceConfigCurrentSource(contentToken: string): CurrentSourceSelection {
  return { chainKind: 'api', stage: INTERFACE_CONFIG_STAGE, sourceKind: 'current', expectedCurrentToken: contentToken }
}

export type InterfaceConfigItem = {
  interfaceId: string
  name?: string | null
  method?: string | null
  path?: string | null
  fullPath?: string | null
  softwareRepositoryId?: string | null
  softwareRepositoryName?: string | null
  source: 'automatic' | 'manual'
  availability: 'available' | 'unavailable'
}

export type MatchReportMaterial = { sourceBlockId: string; locator: string; quote?: string }
export type MatchReportField = { dimension: string; fieldPath?: string | null; note: string; judgment: 'supports' | 'matches' }
export type MatchReportQuote = { locator: string; quote: string }
export type MatchReportFit = 'direct' | 'semantic' | 'possible'
/**
 * ready: matched with sufficient evidence, definition unchanged.
 * drifted: matched, but the definition moved after the frozen match.
 * needs_choice: the summary assessed it, the evidence rule could not back it.
 * unbound: no longer resolves in the current project's repositories.
 */
export type MatchReportCandidateStatus = 'ready' | 'drifted' | 'needs_choice' | 'unbound'
export type MatchReportCoverage = {
  interfaceId: string
  fit: MatchReportFit
  versionChanged: boolean
  fields: MatchReportField[]
  /** Field differences the summary could not prove; they are never listed as evidence. */
  unverifiedFields?: number
  quotes: MatchReportQuote[]
}
export type MatchReportCandidate = {
  interfaceId: string
  name: string
  method: string
  path: string
  softwareRepositoryName: string
  fit: MatchReportFit
  status?: MatchReportCandidateStatus
  /** Already in the current selection; listed for judgement, not for adding. */
  selected?: boolean
  recordVersion?: number | null
  matchedRecordVersion?: number | null
}
export type MatchReportAction = {
  actionId: string
  order: number
  scenarioId: string
  scenarioTitle: string
  verb: string
  object: string
  required: boolean
  material: MatchReportMaterial[]
  coverage: MatchReportCoverage[]
  candidates: MatchReportCandidate[]
  reasonCode?: string | null
  reasonDetail?: string | null
}
export type InterfaceConfigMatchReport = { actions: MatchReportAction[] }

export type InterfaceConfig = {
  schemaVersion: 'api_interface_config/1.0'
  interfaceIds: string[]
  items: InterfaceConfigItem[]
  graph?: DependencyGraph | null
  validation?: DependencyValidation | null
  /** Frozen match projection; absent for manual or legacy configurations. */
  matchReport?: InterfaceConfigMatchReport | null
}

export type LegacySeed = {
  taskId: string
  seedToken: string
  interfaceCount: number
  interfaceConfig: InterfaceConfig
} & ({ kind: 'manual_task' } | { kind: 'confirmed_match'; confirmationId: string })

type LegacySource = { expectedSeedToken: string } & (
  { kind: 'manual_task'; taskId: string } | { kind: 'confirmed_match'; confirmationId: string }
)

export function configLegacySource(seed: LegacySeed): LegacySource {
  return seed.kind === 'manual_task'
    ? { kind: seed.kind, taskId: seed.taskId, expectedSeedToken: seed.seedToken }
    : { kind: seed.kind, confirmationId: seed.confirmationId, expectedSeedToken: seed.seedToken }
}

export type InterfaceConfigCurrent = CurrentStage & {
  interfaceConfig?: InterfaceConfig | null
  capabilities?: { unifiedEnabled: boolean; matchEnabled: boolean; dependencyGraphEnabled?: boolean }
  legacySeed?: LegacySeed | null
}

export type InterfaceConfigCandidate = CandidateDetail & { editable: boolean; interfaceConfig: InterfaceConfig; adoptedSource?: ConfigContinuationIdentity | null }
export type InterfaceConfigSummary = CandidateSummary & { interfaceCount: number }
export type ConfigContinuationIdentity = { candidateId: string; contentToken: string }
export type ConfigContinuation = ConfigContinuationIdentity & {
  snapshotId: string
  attemptId: string | null
  errorCode?: string | null
  errorMessage?: string | null
}
export type ConfigRetryObservation = Pick<ConfigContinuation, 'candidateId' | 'snapshotId' | 'contentToken' | 'attemptId'>
export type ConfigExtractionTarget = { attemptId: string; confirmationId: null; configCandidateId: string; configSnapshotId: string; currentToken: string }

export function configExtractionTarget(receipt: ConfigContinuation): ConfigExtractionTarget | undefined {
  if (!receipt.attemptId) return
  return { attemptId: receipt.attemptId, confirmationId: null, configCandidateId: receipt.candidateId,
    configSnapshotId: receipt.snapshotId, currentToken: receipt.contentToken }
}
export type InterfaceConfigAttempt = {
  attemptId: string
  status: 'queued' | 'running' | 'succeeded' | 'empty' | 'failed'
  candidateId?: string | null
  errorCode?: string | null
  errorMessage?: string | null
  warnings?: string[]
}

type CandidateGuard = { expectedCandidateToken: string; expectedAttemptId: string }
export type ConfigRunBase =
  | { kind: 'current'; expectedCurrentToken: string }
  | ({ kind: 'candidate'; candidateId: string } & CandidateGuard)
  | { kind: 'legacy'; legacySource: LegacySource }

export type ConfigChanges = { addInterfaceIds?: string[]; removeInterfaceIds?: string[]; graph?: DependencyGraph }
type ConfigRun = { requestId: string; connectionId: string } & (
  { base?: ConfigRunBase; retryAttemptId?: never } | { retryAttemptId: string; base?: never }
)
/** Write receipt: candidate identity and version, the detail is a separate read. */
type CandidateReceipt = {
  candidateId: string
  candidateToken: string
  snapshotId: string
  currentAttemptId?: string | null
  replayed: boolean
}
type ScenarioCollectionRequest = ScenarioCollectionSource & { requireCurrent?: true }

function path(requirementId: string) {
  return `/v1/requirements/${encodeURIComponent(requirementId)}/generation/api/stages/${INTERFACE_CONFIG_STAGE}`
}

function send<T>(url: string, body: object, method = 'POST') {
  return request<T>(url, { method, body: JSON.stringify(body) })
}

export const interfaceConfigApi = {
  current: (requirementId: string, signal?: AbortSignal) =>
    request<InterfaceConfigCurrent>(`${path(requirementId)}/current`, { signal, cache: 'no-store' }),
  continuation: async (requirementId: string, identity?: ConfigContinuationIdentity, signal?: AbortSignal) => {
    const query = identity ? `?${new URLSearchParams(identity)}` : ''
    const result = checked<{ continuation: ConfigContinuation | null }>(
      await request<unknown>(`${path(requirementId)}/continuation${query}`, { signal }), item => {
        if (!record(item)) return false
        const value = item.continuation
        return value === null || record(value) && typeof value.candidateId === 'string' && Boolean(value.candidateId) &&
          typeof value.snapshotId === 'string' && Boolean(value.snapshotId) && typeof value.contentToken === 'string' && Boolean(value.contentToken) &&
          (value.attemptId === null || typeof value.attemptId === 'string' && Boolean(value.attemptId)) &&
          (value.errorCode == null || typeof value.errorCode === 'string') && (value.errorMessage == null || typeof value.errorMessage === 'string') &&
          (!identity || value.candidateId === identity.candidateId && value.contentToken === identity.contentToken)
      })
    return result.continuation
  },
  list: (requirementId: string, page: number, pageSize: number) =>
    request<Omit<CandidateList, 'items'> & { items: InterfaceConfigSummary[] }>(`${path(requirementId)}/candidates?page=${page}&pageSize=${pageSize}`),
  detail: (requirementId: string, candidateId: string) =>
    request<InterfaceConfigCandidate>(`${path(requirementId)}/candidates/${encodeURIComponent(candidateId)}`),
  run: (requirementId: string, body: ConfigRun) =>
    send<CandidateRunResult & { status: 'queued' | 'failed' }>(`${path(requirementId)}/candidate-run`, body),
  attempt: (requirementId: string, attemptId?: string) =>
    request<{ attempt: InterfaceConfigAttempt | null }>(`${path(requirementId)}/attempts/${attemptId ? encodeURIComponent(attemptId) : 'latest'}`),
  create: (requirementId: string, body: { requestId: string; legacySource?: LegacySource } & ConfigChanges) =>
    send<CandidateReceipt>(`${path(requirementId)}/candidates`, body),
  edit: (requirementId: string, candidateId: string, body: { requestId: string } & CandidateGuard & ConfigChanges) =>
    send<CandidateReceipt>(`${path(requirementId)}/candidates/${encodeURIComponent(candidateId)}`, body, 'PATCH'),
  derive: (requirementId: string, candidateId: string, body: { requestId: string } & CandidateGuard & ConfigChanges) =>
    send<{ candidateId: string }>(`${path(requirementId)}/candidates/${encodeURIComponent(candidateId)}/derive`, body),
  checkAdoption: (requirementId: string, body: CandidateAdoptBody) =>
    send<AdoptionCheck>(`${path(requirementId)}/adoption/check`, body),
  adopt: (requirementId: string, body: CandidateAdoptBody) =>
    generationCandidatesApi.adopt(requirementId, 'api', INTERFACE_CONFIG_STAGE, body),
  previewScenario: async (requirementId: string, body: ScenarioCollectionRequest) =>
    checked<ScenarioCollectionPreview>(await request<unknown>(`${path(requirementId)}/scenario-collection/preview`, {
      method: 'POST', body: JSON.stringify(body),
    }, { normalizeListResponse: false }), value =>
      record(value) && value.candidateId === body.candidateId && value.contentToken === body.contentToken &&
      value.scenarioId === body.scenarioId && typeof value.title === 'string' && Array.isArray(value.inputs) && Array.isArray(value.items)),
  importScenario: (requirementId: string, body: ScenarioCollectionRequest & { requestId: string; name: string }) =>
    send<ScenarioImportReceipt>(`${path(requirementId)}/scenario-collection/import`, body),
  continueExtraction: (requirementId: string, body: { requestId: string; connectionId: string; observed: ConfigRetryObservation }) =>
    generationCandidatesApi.run(requirementId, 'api', 'interface_extract', {
      requestId: body.requestId, connectionId: body.connectionId,
      requiredCurrentSource: interfaceConfigCurrentSource(body.observed.contentToken),
      continuationRetry: { expectedAttemptId: body.observed.attemptId },
    }),
  extraction: async (requirementId: string, target: ConfigExtractionTarget, signal: AbortSignal) => {
    const url = `/v1/requirements/${encodeURIComponent(requirementId)}/generation/api/stages/interface_extract/attempts/${encodeURIComponent(target.attemptId)}`
    return checked<ExtractionAttempt>(await request<unknown>(url, { signal }), item =>
      record(item) && record(item.interfaceConfigRef) && item.interfaceConfigRef.candidateId === target.configCandidateId &&
      item.interfaceConfigRef.snapshotId === target.configSnapshotId &&
      isExtractionAttempt(item) && item.attemptId === target.attemptId && item.confirmationId === null)
  },
}

export function configErrorData(error: unknown) {
  return error instanceof ApiError ? error.data as { reason?: string; attemptId?: string; validation?: DependencyValidation } | null : null
}
