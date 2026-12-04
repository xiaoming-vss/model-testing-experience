import type { ExtractionAttempt, MatchCandidate, MatchDraft, MatchRun } from './apiInterfaceMatch.api'

type RecordValue = Record<string, unknown>
type Check = (value: unknown) => boolean
export const record = (value: unknown): value is RecordValue =>
  typeof value === 'object' && value !== null && !Array.isArray(value)
export const id = (value: unknown): value is string => typeof value === 'string' && value.trim().length > 0
const text = (value: unknown) => typeof value === 'string'
const bool = (value: unknown) => typeof value === 'boolean'
export const integer = (value: unknown): value is number => typeof value === 'number' && Number.isSafeInteger(value) && value >= 0
const version = (value: unknown) => integer(value) && value > 0
export const oneOf = (...values: string[]): Check => value => typeof value === 'string' && values.includes(value)
const nullable = (check: Check): Check => value => value === null || check(value)
const optional = (check: Check): Check => value => value === undefined || check(value)
const list = (check: Check): Check => value => Array.isArray(value) && value.every(check)
const mapping = (check: Check): Check => value => record(value) && Object.values(value).every(check)
export const fields = (checks: Record<string, Check>): Check => value =>
  record(value) && Object.entries(checks).every(([key, check]) => check(value[key]))

const refChecks = { interfaceId: id, recordVersion: version }
const ref = fields(refChecks)
const selection = fields({ ...refChecks, definitionDigest: id, origin: oneOf('preselected', 'candidate', 'manual_supplement') })
const gap = fields({ code: id, scenarioId: id, actionId: optional(nullable(id)), detail: id })
const invalidation = fields({
  reason: id, actionId: optional(id), previousActionId: optional(id), interfaceId: optional(id),
  expectedVersion: optional(version), actualVersion: optional(version),
})
const draftFields = fields({
  draftRevision: integer, selections: mapping(nullable(selection)), repositoryReviews: mapping(nullable(id)),
  invalidations: list(invalidation), eligibleScenarioIds: list(id), replayed: optional(bool),
})

export function isMatchDraft(value: unknown): value is MatchDraft {
  return draftFields(value)
}

const action = fields({
  actionId: id, order: version, verb: id, object: id, required: bool, sourceBlockIds: list(id),
  preconditions: list(fields({ constraintId: id, text: id, basisStatus: oneOf('explicit', 'inferred', 'needs_confirmation') })),
  stateTransition: optional(nullable(fields({ from: optional(nullable(text)), to: optional(nullable(text)) }))),
})
const dependency = fields({
  fromActionId: id, toActionId: id, kind: oneOf('sequence', 'state', 'data'),
  binding: optional(nullable(fields({
    fromPointer: optional(nullable(text)), toPointer: optional(nullable(text)), valueName: optional(nullable(text)),
  }))),
})
const scenario = fields({ scenarioId: id, title: id, actions: list(action), dependencies: list(dependency), unresolved: list(gap) })
const assessment = fields({
  candidateRef: ref, fit: oneOf('direct', 'semantic', 'possible', 'conflict'), evidenceIds: list(id),
  differences: list(fields({ dimension: id, judgment: id, note: id, fieldPath: optional(nullable(text)) })),
})
const actionResult = fields({
  actionId: id, matchStatus: oneOf('clear', 'needs_choice', 'unmatched', 'search_incomplete'),
  preselectedRef: optional(nullable(ref)), assessments: list(assessment), unresolved: list(gap),
})
const catalog = fields({
  ...refChecks, softwareRepositoryId: id, softwareRepositoryName: text, name: text, method: id, fullPath: id,
  sourceVersion: nullable(text), definitionDigest: id, description: text, generatable: bool,
  requestSummary: fields({ bodyType: text, fields: list(text), query: list(text) }),
  responseSummary: fields({ status: integer, fields: list(text) }),
})
const candidateFields = fields({
  candidateId: id, candidateVersion: id, coverageToken: nullable(id), scenarios: list(scenario),
  actionMatches: list(actionResult), catalog: list(catalog), coverageGaps: list(gap),
  evidence: list(fields({ evidenceId: id, sourceBlockId: id, locator: optional(nullable(text)), quote: id })),
})

const extractionFields = fields({
  attemptId: id, status: oneOf('pending', 'claimed', 'running', 'success', 'failed', 'canceled', 'error'),
  candidateId: nullable(id), confirmationId: nullable(id), errorMessage: text,
})
export function isExtractionAttempt(value: unknown): value is ExtractionAttempt {
  return extractionFields(value)
}

const confirmation = fields({
  confirmationId: id, extractionAttemptId: id, scopeDigest: id,
  latestExtractionAttempt: optional(nullable(extractionFields)),
})
const runFields = fields({
  runId: id, previousRunId: nullable(id), attemptId: id,
  status: oneOf('queued', 'running', 'awaiting_confirmation', 'confirmed', 'failed'),
  freshness: oneOf('current', 'needs_review', 'superseded'), failureReason: optional(id),
  invalidations: list(invalidation),
  repositories: list(fields({
    softwareRepositoryId: optional(id), name: optional(text),
    status: oneOf('complete', 'empty', 'failed', 'binding_stale', 'limited'),
  })),
})

function isCandidate(value: unknown): value is MatchCandidate {
  if (!candidateFields(value) || !draftFields(value)) return false
  const draft = value as MatchCandidate
  const scenarios = new Set(draft.scenarios.map(item => item.scenarioId))
  const actions = new Set(draft.scenarios.flatMap(item => item.actions.map(action => action.actionId)))
  const matches = new Set(draft.actionMatches.map(item => item.actionId))
  const refs = new Set(draft.catalog.map(item => `${item.interfaceId}:${item.recordVersion}`))
  return scenarios.size === draft.scenarios.length && matches.size === draft.actionMatches.length &&
    matches.size === actions.size && [...matches].every(actionId => actions.has(actionId)) &&
    draft.eligibleScenarioIds.every(scenarioId => scenarios.has(scenarioId)) &&
    Object.keys(draft.selections).every(actionId => actions.has(actionId)) &&
    Object.keys(draft.repositoryReviews).every(scenarioId => scenarios.has(scenarioId)) &&
    draft.scenarios.every(item => item.dependencies.every(edge => actions.has(edge.fromActionId) && actions.has(edge.toActionId))) &&
    draft.actionMatches.every(item => item.assessments.every(({ candidateRef }) => refs.has(`${candidateRef.interfaceId}:${candidateRef.recordVersion}`)))
}

export function isMatchRun(value: unknown): value is MatchRun {
  if (!record(value) || !runFields(value)) return false
  const hasCandidate = value.status === 'awaiting_confirmation' || value.status === 'confirmed'
  if (hasCandidate ? !isCandidate(value) : value.candidateId !== undefined) return false
  return value.status === 'confirmed' ? confirmation(value.confirmation) : value.confirmation === undefined
}

export function checked<T>(value: unknown, accepts: (value: unknown) => boolean): T {
  if (!accepts(value)) throw new Error('接口匹配服务返回了无效响应，请重试。')
  return value as T
}
