import { ApiError, request } from '@/shared/api/request'

export type InterfaceRef = { interfaceId: string; recordVersion: number }
export type MatchSelection = InterfaceRef & {
  definitionDigest: string
  origin: 'preselected' | 'candidate' | 'manual_supplement'
}
export type MatchCatalogEntry = InterfaceRef & {
  softwareRepositoryId: string
  softwareRepositoryName: string
  name: string
  method: string
  fullPath: string
  sourceVersion: string | null
  definitionDigest: string
  description: string
  generatable: boolean
  requestSummary: { bodyType: string; fields: string[]; query: string[] }
  responseSummary: { status: number; fields: string[] }
}
export type MatchGap = { code: string; scenarioId: string; actionId?: string | null; detail: string }
export type MatchAction = {
  actionId: string
  order: number
  verb: string
  object: string
  required: boolean
  sourceBlockIds: string[]
  preconditions: { constraintId: string; text: string; basisStatus: string }[]
  stateTransition: { from?: string | null; to?: string | null } | null
}
export type MatchScenario = {
  scenarioId: string
  title: string
  actions: MatchAction[]
  dependencies: {
    fromActionId: string
    toActionId: string
    kind: 'sequence' | 'state' | 'data'
    binding?: { fromPointer?: string | null; toPointer?: string | null; valueName?: string | null } | null
  }[]
  unresolved: MatchGap[]
}
export type MatchAssessment = {
  candidateRef: InterfaceRef
  fit: 'direct' | 'semantic' | 'possible' | 'conflict'
  evidenceIds: string[]
  differences: { dimension: string; judgment: string; note: string; fieldPath?: string | null }[]
}
export type MatchActionResult = {
  actionId: string
  matchStatus: 'clear' | 'needs_choice' | 'unmatched' | 'search_incomplete'
  preselectedRef: InterfaceRef | null
  assessments: MatchAssessment[]
  unresolved: MatchGap[]
}
export type MatchEvidence = {
  evidenceId: string
  sourceBlockId: string
  locator?: string | null
  quote: string
}
export type MatchInvalidation = {
  reason: string
  actionId?: string
  previousActionId?: string
  interfaceId?: string
  expectedVersion?: number
  actualVersion?: number
}
export type MatchCoverage = {
  code: string
  interfaceKey: string
  actionId: string
  constraintId?: string
}
export type ApiMatchContext = {
  confirmationId: string
  scenarioIds: string[]
  excludedScenarioIds: string[]
  scenarios: MatchScenario[]
  coverageGaps: MatchGap[]
  evidence: MatchEvidence[]
}
export type MatchDraft = {
  draftRevision: number
  selections: Record<string, MatchSelection | null>
  repositoryReviews: Record<string, string | null>
  eligibleScenarioIds: string[]
  invalidations: MatchInvalidation[]
}
export type MatchCandidate = MatchDraft & {
  candidateId: string
  candidateVersion: string
  coverageToken: string | null
  scenarios: MatchScenario[]
  actionMatches: MatchActionResult[]
  catalog: MatchCatalogEntry[]
  evidence: MatchEvidence[]
  coverageGaps: MatchGap[]
}
export type MatchRun = {
  runId: string
  previousRunId: string | null
  attemptId: string
  status: 'queued' | 'running' | 'awaiting_confirmation' | 'confirmed' | 'failed'
  freshness: 'current' | 'needs_review' | 'superseded'
  failureReason?: string
  invalidations: MatchInvalidation[]
  repositories: {
    softwareRepositoryId?: string
    name?: string
    status: 'complete' | 'empty' | 'failed' | 'binding_stale' | 'limited'
  }[]
  confirmation?: { confirmationId: string; extractionAttemptId: string; scopeDigest: string }
} & (MatchCandidate | { candidateId?: undefined })

type ConnectionCommand = { requestId: string; connectionId: string }
export type MatchDraftChange = {
  changes: { actionId: string; selection: MatchSelection | null }[]
  repositoryReviews: { scenarioId: string; coverageToken: string; acknowledged: boolean }[]
}
export type MatchConfirmScope = {
  scenarioIds: string[]
  acknowledgeExcludedScenarioIds: string[]
}
type RunReceipt = { runId: string; attemptId: string; status: 'queued' | 'failed'; replayed: boolean }
type ExtractionReceipt = {
  confirmationId: string
  extractionAttemptId: string
  matchCurrentToken?: string
  status: 'extract_queued'
  replayed: boolean
}

function path(requirementId: string) {
  return `/v1/requirements/${encodeURIComponent(requirementId)}/generation/api/interface-match`
}

function send<T>(url: string, body: object, method = 'POST') {
  return request<T>(url, { method, body: JSON.stringify(body) })
}

export const apiInterfaceMatch = {
  latest: (id: string, signal?: AbortSignal) =>
    request<{ run: MatchRun | null }>(`${path(id)}/runs/latest`, { signal }),
  start: (id: string, body: ConnectionCommand) =>
    send<RunReceipt>(`${path(id)}/runs`, body),
  retry: (id: string, runId: string, body: ConnectionCommand & { reason: 'match_failed' | 'refresh_sources' }) =>
    send<RunReceipt>(`${path(id)}/runs/${runId}/retry`, body),
  update: (id: string, runId: string, body: MatchDraftChange & { requestId: string; expectedDraftRevision: number }) =>
    send<MatchDraft>(`${path(id)}/runs/${runId}/selection`, body, 'PATCH'),
  confirm: (id: string, runId: string, body: ConnectionCommand & MatchConfirmScope & { candidateId: string; expectedDraftRevision: number }) =>
    send<ExtractionReceipt>(`${path(id)}/runs/${runId}/confirm`, body),
  retryExtraction: (id: string, confirmationId: string, body: ConnectionCommand & { failedAttemptId: string }) =>
    send<ExtractionReceipt>(`${path(id)}/confirmations/${confirmationId}/retry-extraction`, body),
}

export function matchErrorData(error: unknown) {
  return error instanceof ApiError ? error.data as { reason?: string; capability?: string } | null : null
}

export type ApiMatchOutputSources = {
  coverageGaps: MatchCoverage[]
  cases: { caseOrderNo: number; name: string; interfaceId: string; recordVersion: number; actionIds: string[] }[]
}
