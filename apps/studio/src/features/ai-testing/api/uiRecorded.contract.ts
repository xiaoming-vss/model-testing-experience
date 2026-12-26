import type { UiTestCase, UiTestCaseRunStepResult } from '@/services/api'

export type UiRecordedWriteMode = 'read_only' | 'allow_write'

type UiRecordedExecution = {
  requestId: string
  connectionId: string
  functionCaseIds: string[]
  gitlabConnectionId?: string
  ephemeralLoginNote?: string | null
  instruction?: string
}
export type UiRecordedRunBody = UiRecordedExecution & {
  environmentId: string
  writeMode?: UiRecordedWriteMode
  sourceProfileCandidateId?: string | null
  sourceRepositoryId?: string | null
  sourceCommitMode?: 'profile' | 'latest'
}
export type UiRecordedRetryBody = UiRecordedExecution & {
  expectedCandidateToken: string
  environmentId?: string | null
  writeMode?: UiRecordedWriteMode | null
}
export type UiRecordedStepMapping = {
  sourceStepNo: number
  sourceAction: string
  sourceExpected: string
  mappedStepOrders: number[]
  expectationCoverage: { quote: string; status: string; stepOrder: number | null; reason: string }[]
}
export type UiRecordedReplay = {
  runId: string
  status: 'not_run' | 'pending' | 'queued' | 'claimed' | 'running' | 'success' | 'failed' | 'error' | 'canceled' | 'skipped'
  durationMs: number | null
  failedStepOrder: number | null
  errorMessage: string
  tracePath: string
  stepResults: UiTestCaseRunStepResult[]
}
export type UiRecordedCaseItem = {
  functionCaseId: string
  functionCaseTitle: string
  module: string
  name: string
  status: 'verified' | 'partial' | 'blocked' | 'suspected_defect'
  coverage: 'full' | 'partial' | 'excluded'
  limitations: string[]
  blockingCategory: null | 'auth' | 'permission' | 'captcha' | 'test_data' | 'environment'
    | 'locator_ambiguous' | 'write_mode_required' | 'high_risk_action' | 'replay_unavailable' | 'repair_exhausted'
  blockingReason: string | null
  repairRounds: number
  stepsJson: UiTestCase['stepsJson']
  stepMapping: UiRecordedStepMapping[]
  replay: UiRecordedReplay | null
  metrics: {
    exploreDurationMs: number
    replayDurationMs: number
    llmCalls: number
    sourceFilesRead: number
    cacheHits: number
  }
}
export type UiRecordedCasesArtifact = {
  schemaVersion: 'ui_recorded_cases/1.0'
  environmentId: string
  environmentName: string
  baseUrl: string
  writeMode: UiRecordedWriteMode
  sourceRepository: {
    softwareRepositoryId: string
    pathWithNamespace: string
    branch: string
    commit: string
    sourceConsulted: boolean
  } | null
  cases: UiRecordedCaseItem[]
}
