import type { UiRecordedCasesArtifact } from './uiRecorded.contract'
/** Candidate read contracts and target contracts for subsequent write flows. */
import type { ApiMatchCaseSource, ApiMatchContext, ApiMatchOutputSources, MatchCoverage } from './apiInterfaceMatch.api'
import type { UiGenerationSourceInputs } from './generationChain.api'
export type CandidateChainKind = 'requirement_analysis' | 'function' | 'api' | 'ui' | 'perf'
export type CandidateDisposition = 'available' | 'rejected'
export type CandidateSourceTrace = {
  chainKind: CandidateChainKind
  stage: string
  sourceKind: 'current' | 'candidate'
  candidateId: string
  snapshotId: string
}
type CandidateBasisSource = {
  chainKind: CandidateChainKind
  stage: string
  sourceKind?: 'current' | 'candidate' | null
  candidateId: string
  snapshotId: string
  direct: boolean
}
export type CandidateSummary = {
  candidateId: string
  snapshotId: string
  candidateToken: string
  currentAttemptId: string | null
  derivedFromCandidateId: string | null
  disposition: CandidateDisposition
  generationMode: 'current' | 'trial'
  frozenAt: string | null
  createdBy: string
  createdAt: string
  isCurrent: boolean
}
export type CandidateList = {
  items: CandidateSummary[]
  total: number
  page: number
  pageSize: number
}
type PerfIssue = {index:number; kind:'prepare'|'fix'|'human'|'upstream';reason:string;action:string}
export type PerfAudit = {
  status:'verified'|'incomplete'|'unreviewed'
  initial: PerfIssue[]
  items: {id:string; name:string; state:'fixed'|'human'|'pass'|'unreviewed'; issues:PerfIssue[]
    changes:{path:string;before:string;after:string;reason:string}[]}[]
}
export type PerfReview = {
  audit?: PerfAudit
  interfaces: {id: string; method: string; path: string; repository: string; status: string; reason: string}[]
  checks: {plan: string; issues: string[]}[]
  variables: string[]
  datasets: string[]
  prerequisites: string[]
  matchingEnvironments: number
}

export type AgentCheck = {
  candidateId: string
  snapshotId: string
  round: number
  state: 'unchecked' | 'ask_user' | 'investigate' | 'upstream' | 'ready' | 'user_decision' | 'limit' | 'revised'
  summary: string | null
  suggestion: string | null
  questions: { id: string; question: string; location: string; critical: boolean; route: 'material' | 'scope' | 'current' }[]
  answers: { id: string; answer: string; evidence: string; source: 'user_relay' | 'document' | 'history' | 'code' | 'inference' }[]
  parentId: string | null
  childId: string | null
}

export type CandidateReference = {
  chainKind: CandidateChainKind
  stage: string
  candidateId?: string | null
  attemptId?: string | null
  relation: 'current' | 'downstream' | 'revision_parent' | 'active_attempt'
  isCurrent: boolean
}

export type CandidateDetail = CandidateSummary & {
  uiRecordedCases?: UiRecordedCasesArtifact | null
  blockingReferences?: CandidateReference[]
  agentCheck?: AgentCheck
  perfReview?: PerfReview
  apiMatchContext?: ApiMatchContext
  apiMatchCaseSources?: ApiMatchOutputSources
  apiMatchDesignCoverage?: { coverageGaps: MatchCoverage[] }
  content: string
  format: string
  sourceInputs?: UiGenerationSourceInputs | null
  materialContent?: string | null
  sourceTrace?: CandidateSourceTrace[]
  basisSources?: CandidateBasisSource[]
}
type AdoptionBlockReason =
  | 'concurrent_change'
  | 'empty_interface_selection'
  | 'interface_unavailable'
  | 'dependency_definition_changed'

type SourceNode = { chainKind: CandidateChainKind; stage: string }
export type CandidateSourceSelection = SourceNode & {
  sourceKind: 'candidate'
  candidateId: string
  snapshotId: string
  expectedCandidateToken: string
  expectedCurrentToken?: never
}
export type CurrentSourceSelection = SourceNode & {
  sourceKind: 'current'
  expectedCurrentToken: string
  candidateId?: never
  snapshotId?: never
  expectedCandidateToken?: never
}
export type ReviewDraft = {
  partial: boolean
  attemptId: string
  connectionId: string
  instruction: string
  generationMode: 'current' | 'trial'
  sourceSelections: (CandidateSourceSelection | CurrentSourceSelection)[]
  cases: { case_id: string; case_module: string; case_title: string; precondition: string[]; test_steps: string[]; expected_results: string[] }[]
}
export type CandidateRunBody = {
  functionCaseIds?: string[]
  resumeReviewId?: string
  perfRepositoryIds?: string[]
  includePerfReference?: boolean
  continuationRetry?: { expectedAttemptId: string | null }
  requiredCurrentSource?: CurrentSourceSelection
  uiSurfaceBrowser?: import('./generationChain.api').UiSurfaceBrowserInput
  connectionId: string
  requestId?: string
  instruction?: string | null
  configJson?: unknown
  sourceRepositoryId?: string | null
  sourceProfileCandidateId?: string | null
  sourceCommitMode?: 'profile' | 'latest'
  gitlabConnectionId?: string
} & (
  | { generationMode?: 'current'; sourceSelections?: [] }
  | { generationMode: 'trial'; sourceSelections: (CandidateSourceSelection | CurrentSourceSelection)[] }
)
export type CandidateAdoptBody = {
  action: 'adopt'
  candidateId: string
  expectedCandidateToken: string
  expectedAttemptId: string
  expectedCurrentToken: string
  requestId: string
  continueAfter?: boolean
  connectionId?: string
  instruction?: string
  gitlabConnectionId?: string
  comment?: string
}
export type CandidateEditBody = {
  expectedCandidateToken: string
  expectedAttemptId: string
  content: string
}
export type CandidateDeriveBody = CandidateEditBody & { requestId: string }
export type CandidateRevisionBody = {
  perfReviewOnly?: boolean
  expectedCandidateToken: string
  expectedAttemptId: string
  connectionId: string
  instruction: string
  requestId: string
  attachmentFileIds?: string[]
  gitlabConnectionId?: string
}
export type CandidateDeriveResult = {
  requestId: string
  candidateId: string
  candidateToken: string
  snapshotId: string
}
export type CandidateDispositionBody = {
  action: 'reject' | 'delete'
  expectedCandidateToken: string
  requestId: string
  comment?: string
}
export type CandidateDispositionResult = {
  requestId: string
  candidateId: string
  disposition: 'rejected' | 'deleted'
  candidateToken: string | null
}
export type FunctionReview = Record<string, 'confirm' | 'reject'>

export type CurrentImportBody = {
  appendToSuiteId?: string
  selectedCaseNames?: string[]
  functionReview?: FunctionReview
  perfFiles?: Record<string,string>
  expectedCurrentToken: string
  expectedLineageHash: string
  previewToken: string
  requestId: string
  targetId?: string
  confirmOverwrite?: boolean
}
export type CandidateRunResult = { requestId: string; attemptId: string; replayed: boolean }
export type UpstreamDriftItem = {
  chainKind: CandidateChainKind
  stage: string
  usedCandidateId: string
  usedSnapshotId: string
  currentCandidateId: string | null
  currentSnapshotId: string | null
  status: 'outdated' | 'cleared'
}
export type CurrentStage = {
  uiRecordedCases?: UiRecordedCasesArtifact | null
  upstreamDrift?: UpstreamDriftItem[]
  functionReview?: FunctionReview
  perfReview?: PerfReview
  perfDatasets?: string[]
  stage: string
  currentToken: string
  candidateId: string | null
  sourceAttemptId?: string | null
  content: string | null
  format: string | null
  invalidatedAt: string | null
  invalidatedReason: string | null
  active: boolean
  sourceInputs?: UiGenerationSourceInputs | null
  materialContent?: string | null
  sourceTrace?: CandidateSourceTrace[]
  basisSources?: CandidateBasisSource[]
}
export type CandidateRelationsView = {
  candidateId: string
  snapshotId: string
  currentToken: string
  sourceAttemptId: string | null
  resultYaml: string
  status: string
  attemptId: string | null
  errorMessage: string
  caseRelations: Record<string, unknown> | null
}
export type CandidateAdoptResult = {
  requestId: string
  candidateId: string
  contentToken: string
  replayed: boolean
  continuationAttemptId?: string | null
  continuationError?: string
}
export type CurrentImportPreview = {
  uiImportItems?: {
    name: string
    module: string
    stepCount: number
    softwareRepositoryId: string | null
    conflictCaseId: string | null
    bindings: { functionCaseId: string; functionCaseTitle: string; coverage: 'full' | 'partial'; limitations: string }[]
  }[]
  apiMatchCaseSources?: ApiMatchOutputSources
  currentToken: string
  fullLineageHash: string
  contentHash: string
  basisHash: string
  candidateId: string
  targetId: string
  previewToken: string
  previewExpiresAt: number
  requiresConfirmation: boolean
  conflicts: Record<string, unknown>[]
}
export type CurrentImportRecord = {
  importId: string
  targetType: string
  targetId: string
  changedCaseIds: string[]
  targetCaseCount: number
  sourceCandidateId?: string
  apiMatchCaseSources?: Record<string, ApiMatchCaseSource>
  apiMatchCoverageGaps?: MatchCoverage[]
}
export type CurrentImportResult = {
  imported: boolean
  replayed: boolean
  requiresConfirmation: boolean
  conflicts: Record<string, unknown>[]
  importRecords: CurrentImportRecord[]
  changedCaseIds: string[]
}
export type AdoptionCheck = {
  canAdopt: boolean
  lineageHash: string
  blockingSources: (SourceNode & { reason: AdoptionBlockReason })[]
}
