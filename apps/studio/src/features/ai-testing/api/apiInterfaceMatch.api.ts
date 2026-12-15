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
export type MatchEvidence = {
  evidenceId: string
  sourceBlockId: string
  locator?: string | null
  quote: string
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
export type ExtractionAttempt = {
  attemptId: string
  confirmationId: string | null
  status: 'pending' | 'claimed' | 'running' | 'success' | 'failed' | 'canceled' | 'error'
  candidateId: string | null
  errorMessage: string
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
