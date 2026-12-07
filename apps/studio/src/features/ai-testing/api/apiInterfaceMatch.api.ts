import { ApiError, request } from '@/shared/api/request'
import { checked, fields, id as validId, isExtractionAttempt, isMatchDraft, isMatchRun, oneOf, record } from './apiInterfaceMatch.validation'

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
  stateTransition?: { from?: string | null; to?: string | null } | null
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
  preselectedRef?: InterfaceRef | null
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
export type ExtractionTarget = { attemptId: string; confirmationId: string }
export type ExtractionAttempt = {
  attemptId: string
  confirmationId: string | null
  status: 'pending' | 'claimed' | 'running' | 'success' | 'failed' | 'canceled' | 'error'
  candidateId: string | null
  errorMessage: string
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
  confirmation?: { confirmationId: string; extractionAttemptId: string; scopeDigest: string; latestExtractionAttempt?: ExtractionAttempt | null }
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
type RunReceipt = { previousRunId?: string; runId: string; attemptId: string; status: 'queued' | 'failed'; replayed: boolean }
type ExtractionReceipt = {
  requirementId?: string
  requestId?: string
  runId?: string
  candidateId?: string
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

async function readRun(requirementId: string, runId: string | null, signal?: AbortSignal) {
  const value = await request<unknown>(`${path(requirementId)}/runs/${runId ? encodeURIComponent(runId) : 'latest'}`, { signal })
  return checked<{ run: MatchRun | null }>(value, item => record(item) &&
    (runId ? isMatchRun(item.run) && item.run.runId === runId : item.run === null || isMatchRun(item.run)))
}

async function runReceipt(value: Promise<unknown>, previousRunId?: string) {
  return checked<RunReceipt>(await value, receipt => record(receipt) &&
    fields({ runId: validId, attemptId: validId, status: oneOf('queued', 'failed'), replayed: v => typeof v === 'boolean' })(receipt) &&
    receipt.previousRunId === previousRunId && (!previousRunId || receipt.runId !== previousRunId))
}

async function extractionReceipt(response: Promise<unknown>, identity: Record<string, string>, confirm: boolean) {
  return checked<ExtractionReceipt>(await response, item => record(item) &&
    fields({ confirmationId: validId, extractionAttemptId: validId, status: oneOf('extract_queued'), replayed: value => typeof value === 'boolean' })(item) &&
    (!confirm || validId(item.matchCurrentToken)) &&
    Object.entries(identity).every(([key, value]) => item[key] === undefined || item[key] === value))
}

export const apiInterfaceMatch = {
  latest: (requirementId: string, signal?: AbortSignal) => readRun(requirementId, null, signal),
  read: (requirementId: string, runId: string, signal?: AbortSignal) => readRun(requirementId, runId, signal),
  start: (requirementId: string, body: ConnectionCommand) =>
    runReceipt(send(`${path(requirementId)}/runs`, body)),
  retry: (requirementId: string, runId: string, body: ConnectionCommand & { reason: 'match_failed' | 'refresh_sources' }) =>
    runReceipt(send(`${path(requirementId)}/runs/${runId}/retry`, body), runId),
  update: async (requirementId: string, runId: string, body: MatchDraftChange & { requestId: string; expectedDraftRevision: number }) =>
    checked<MatchDraft>(await send(`${path(requirementId)}/runs/${runId}/selection`, body, 'PATCH'),
      item => isMatchDraft(item) && item.draftRevision === body.expectedDraftRevision + 1),
  confirm: async (requirementId: string, runId: string, body: ConnectionCommand & MatchConfirmScope & { candidateId: string; expectedDraftRevision: number }) => {
    const identity = { requirementId, requestId: body.requestId, runId, candidateId: body.candidateId }
    const receipt = await extractionReceipt(send(`${path(requirementId)}/runs/${runId}/confirm`, body), identity, true)
    if (Object.keys(identity).some(key => !(key in receipt))) {
      const { run } = await readRun(requirementId, runId).catch(() => { throw new Error('暂时无法核对确认回执，请重试上次请求。') })
      if (run?.candidateId !== body.candidateId || run.confirmation?.confirmationId !== receipt.confirmationId ||
        run.confirmation.extractionAttemptId !== receipt.extractionAttemptId) {
        throw new Error('确认回执未能关联到当前匹配，请重试上次请求。')
      }
    }
    return receipt
  },
  retryExtraction: async (requirementId: string, confirmationId: string, body: ConnectionCommand & { failedAttemptId: string }, source: { runId: string; candidateId: string; firstAttemptId: string }) => {
    const identity = { requirementId, requestId: body.requestId, confirmationId, runId: source.runId, candidateId: source.candidateId }
    const receipt = await extractionReceipt(send(`${path(requirementId)}/confirmations/${confirmationId}/retry-extraction`, body), identity, false)
    if ([body.failedAttemptId, source.firstAttemptId].includes(receipt.extractionAttemptId)) {
      throw new Error('提取重试回执未返回新的尝试，请重试上次请求。')
    }
    // The attempt and latest-confirmation projections do not bind an attempt to the submitted request ID.
    if (Object.keys(identity).some(key => !(key in receipt))) {
      throw new Error('提取回执缺少本次重试的身份，请重试上次请求。')
    }
    return receipt
  },
  attempt: async (requirementId: string, target: ExtractionTarget, signal?: AbortSignal) => {
    const url = `/v1/requirements/${encodeURIComponent(requirementId)}/generation/api/stages/interface_extract/attempts/${encodeURIComponent(target.attemptId)}`
    return checked<ExtractionAttempt>(await request<unknown>(url, { signal }), item => isExtractionAttempt(item) &&
      item.attemptId === target.attemptId && item.confirmationId === target.confirmationId)
  },
}

export function matchErrorData(error: unknown) {
  return error instanceof ApiError ? error.data as { reason?: string; capability?: string; runId?: string } | null : null
}

export type ApiMatchCaseSource = {
  caseOrderNo: number; name?: string; interfaceId: string; recordVersion: number; actionIds: string[]
  interfaceKey?: string
  designCaseId?: string
  constraintIds?: string[]
}
export type ApiMatchOutputSources = {
  contentHash?: string
  confirmationId?: string
  coverageGaps: MatchCoverage[]
  cases: ApiMatchCaseSource[]
}
