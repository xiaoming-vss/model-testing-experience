import { ApiError, request } from '@/shared/api/request'
import { generationCandidatesApi } from './generationCandidates.api'
import type {
  AdoptionCheck,
  CandidateAdoptBody,
  CandidateDetail,
  CandidateList,
  CandidateRunResult,
  CandidateSummary,
  CurrentSourceSelection,
  CurrentStage,
} from './generationCandidates.contract'
import { checked, isExtractionAttempt, record } from './apiInterfaceMatch.validation'
import type { ExtractionAttempt } from './apiInterfaceMatch.api'

export const INTERFACE_CONFIG_STAGE = 'interface_config'
export const INTERFACE_CONFIG_LABEL = '接口配置'

export function interfaceConfigCurrentSource(contentToken: string): CurrentSourceSelection {
  return { chainKind: 'api', stage: INTERFACE_CONFIG_STAGE, sourceKind: 'current', expectedCurrentToken: contentToken }
}

export type InterfaceMatchEvidence = {
  sourceBlockId: string
  locator: string
  quote: string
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
  recordVersion?: number | null
  definitionDigest?: string | null
  matchReason?: string | null
  matchEvidence?: InterfaceMatchEvidence | null
}

export type InterfaceConfig = {
  schemaVersion: 'api_interface_config/1.0'
  interfaceIds: string[]
  items: InterfaceConfigItem[]
  /** Legacy fields tolerated on historical candidates without rendering graphs or reports. */
  graph?: unknown
  validation?: unknown
  matchReport?: unknown
}

export type LegacySeedSummary = {
  kind: 'manual_task' | 'confirmed_match'
  taskId: string
  confirmationId?: string | null
  seedToken: string
  interfaceCount: number
}

export type LegacySeed = LegacySeedSummary & {
  interfaceConfig: InterfaceConfig
}

export type LegacySeedList = {
  items: LegacySeedSummary[]
  total: number
  page: number
  pageSize: number
}

export type LegacySource = { expectedSeedToken: string } & (
  { kind: 'manual_task'; taskId: string } | { kind: 'confirmed_match'; confirmationId: string }
)

export function configLegacySource(seed: LegacySeedSummary): LegacySource {
  if (seed.kind === 'manual_task') {
    return { kind: seed.kind, taskId: seed.taskId, expectedSeedToken: seed.seedToken }
  }
  if (!seed.confirmationId?.trim()) {
    throw new Error('缺少历史确认标识，无法复制该来源。')
  }
  return { kind: seed.kind, confirmationId: seed.confirmationId, expectedSeedToken: seed.seedToken }
}

export type LegacySourceState = 'none' | 'unique' | 'ambiguous'
export type AutoCaptureBlockedReason = 'disabled' | 'stage_active' | 'ambiguous_legacy_source'

export type ProfileContextRepository = {
  softwareRepositoryId: string
  name: string
  role: 'backend' | 'fullstack'
}

export type InterfaceConfigProfileContext = {
  hasAdoptedProfile: boolean
  profileCandidateId?: string | null
  invalidated?: boolean
  backendRepositories: ProfileContextRepository[]
}

export type InterfaceConfigCurrent = CurrentStage & {
  interfaceConfig?: InterfaceConfig | null
  capabilities?: { unifiedEnabled: boolean; matchEnabled: boolean; dependencyGraphEnabled?: boolean }
  legacySeed?: LegacySeed | null
  legacySourceState?: LegacySourceState
  autoCaptureBlockedReason?: AutoCaptureBlockedReason | null
  profileContext?: InterfaceConfigProfileContext | null
}

export type InterfaceConfigCandidate = CandidateDetail & {
  editable: boolean
  emptyFromCapture?: boolean
  interfaceConfig: InterfaceConfig
  adoptedSource?: ConfigContinuationIdentity | null
}
export type InterfaceConfigSummary = CandidateSummary & { interfaceCount: number }
export type ConfigContinuationIdentity = { candidateId: string; contentToken: string }
export type ConfigContinuation = ConfigContinuationIdentity & {
  snapshotId: string
  attemptId: string | null
  errorCode?: string | null
  errorMessage?: string | null
}
export type ConfigRetryObservation = Pick<ConfigContinuation, 'candidateId' | 'snapshotId' | 'contentToken' | 'attemptId'>
export type ConfigExtractionTarget = {
  attemptId: string
  confirmationId: null
  configCandidateId: string
  configSnapshotId: string
  currentToken: string
}

export function configExtractionTarget(receipt: ConfigContinuation): ConfigExtractionTarget | undefined {
  if (!receipt.attemptId) return
  return {
    attemptId: receipt.attemptId,
    confirmationId: null,
    configCandidateId: receipt.candidateId,
    configSnapshotId: receipt.snapshotId,
    currentToken: receipt.contentToken,
  }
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

export type ConfigChanges = { addInterfaceIds?: string[]; removeInterfaceIds?: string[] }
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

function path(requirementId: string) {
  return `/v1/requirements/${encodeURIComponent(requirementId)}/generation/api/stages/${INTERFACE_CONFIG_STAGE}`
}

function send<T>(url: string, body: object, method = 'POST') {
  return request<T>(url, { method, body: JSON.stringify(body) })
}

export const interfaceConfigApi = {
  current: (requirementId: string, signal?: AbortSignal) =>
    request<InterfaceConfigCurrent>(`${path(requirementId)}/current`, { signal, cache: 'no-store' }),
  legacySources: (requirementId: string, page = 1, pageSize = 20, signal?: AbortSignal) =>
    request<LegacySeedList>(
      `${path(requirementId)}/legacy-sources?page=${page}&pageSize=${pageSize}`,
      { signal },
      { normalizeListResponse: false },
    ),
  continuation: async (requirementId: string, identity?: ConfigContinuationIdentity, signal?: AbortSignal) => {
    const query = identity ? `?${new URLSearchParams(identity)}` : ''
    const result = checked<{ continuation: ConfigContinuation | null }>(
      await request<unknown>(`${path(requirementId)}/continuation${query}`, { signal }),
      item => {
        if (!record(item)) return false
        const value = item.continuation
        return value === null || record(value) && typeof value.candidateId === 'string' && Boolean(value.candidateId) &&
          typeof value.snapshotId === 'string' && Boolean(value.snapshotId) && typeof value.contentToken === 'string' && Boolean(value.contentToken) &&
          (value.attemptId === null || typeof value.attemptId === 'string' && Boolean(value.attemptId)) &&
          (value.errorCode == null || typeof value.errorCode === 'string') && (value.errorMessage == null || typeof value.errorMessage === 'string') &&
          (!identity || value.candidateId === identity.candidateId && value.contentToken === identity.contentToken)
      },
    )
    return result.continuation
  },
  list: (requirementId: string, page: number, pageSize: number) =>
    request<Omit<CandidateList, 'items'> & { items: InterfaceConfigSummary[] }>(`${path(requirementId)}/candidates?page=${page}&pageSize=${pageSize}`),
  detail: (requirementId: string, candidateId: string) =>
    request<InterfaceConfigCandidate>(`${path(requirementId)}/candidates/${encodeURIComponent(candidateId)}`),
  run: async (requirementId: string, body: ConfigRun) => {
    const raw = await send<unknown>(`${path(requirementId)}/candidate-run`, body)
    return checked<CandidateRunResult & { status: 'queued' | 'failed' }>(raw, item =>
      record(item) &&
      item.requestId === body.requestId &&
      typeof item.attemptId === 'string' &&
      Boolean(item.attemptId.trim()) &&
      (item.status === 'queued' || item.status === 'failed'),
    )
  },
  attempt: async (requirementId: string, attemptId?: string) => {
    const res = await request<{ attempt: InterfaceConfigAttempt | null }>(
      `${path(requirementId)}/attempts/${attemptId ? encodeURIComponent(attemptId) : 'latest'}`,
    )
    if (attemptId && res.attempt && res.attempt.attemptId !== attemptId) {
      throw new Error('接口捕获尝试标识不匹配，请刷新后重试。')
    }
    return res
  },
  create: (requirementId: string, body: { requestId: string; interfaceIds?: string[]; legacySource?: LegacySource } & ConfigChanges) =>
    send<CandidateReceipt>(`${path(requirementId)}/candidates`, body),
  edit: (requirementId: string, candidateId: string, body: { requestId: string } & CandidateGuard & ConfigChanges) =>
    send<CandidateReceipt>(`${path(requirementId)}/candidates/${encodeURIComponent(candidateId)}`, body, 'PATCH'),
  derive: (requirementId: string, candidateId: string, body: { requestId: string } & CandidateGuard & ConfigChanges) =>
    send<{ candidateId: string; candidateToken?: string; snapshotId?: string }>(`${path(requirementId)}/candidates/${encodeURIComponent(candidateId)}/derive`, body),
  checkAdoption: (requirementId: string, body: CandidateAdoptBody) =>
    send<AdoptionCheck>(`${path(requirementId)}/adoption/check`, body),
  adopt: (requirementId: string, body: CandidateAdoptBody) =>
    generationCandidatesApi.adopt(requirementId, 'api', INTERFACE_CONFIG_STAGE, body),
  continueExtraction: (requirementId: string, body: { requestId: string; connectionId: string; instruction?: string; observed: ConfigRetryObservation }) =>
    generationCandidatesApi.run(requirementId, 'api', 'interface_extract', {
      requestId: body.requestId,
      connectionId: body.connectionId,
      ...(body.instruction ? { instruction: body.instruction } : {}),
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
  return error instanceof ApiError
    ? error.data as { reason?: string; attemptId?: string } | null
    : null
}
