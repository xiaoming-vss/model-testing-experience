import { request } from '@/shared/api/request'
import type { RequirementDesignKind } from './requirementDesign.api'

export type GenerationChainKind = RequirementDesignKind
export type GenerationChainStageState =
  | 'approved'
  | 'draft'
  | 'invalid'
  | 'running'
  | 'failed'
  | 'not_started'
  | 'imported'

/** One repository candidate from a successful repository profile version. */
export type UiGenerationSourceRepository = {
  repositoryId: string
  pathWithNamespace: string
  role: string
  confidence: number | null
  responsibilitySummary: string
  keyPaths: string[]
  branch: string
  commit: string
  isFrontend: boolean
  available: boolean
  profileError: string
}

export type UiGenerationSourceCurrentProfile = {
  defaultRepositoryId?: string
  candidateId: string
  label: string
  createdAt: string
  repositories: UiGenerationSourceRepository[]
}

export type UiGenerationSourceOptions = {
  defaultRepositoryId?: string
  currentProfile: UiGenerationSourceCurrentProfile | null
}

export type ModuleAgentProgress = {
  id: string
  module: string
  status: 'queued' | 'running' | 'repairing' | 'completed' | 'failed' | 'canceled'
  elapsedMs: number
  caseCount: number
  pointCount?: number
  repairAttempt: number
}

export type ModuleGenerationProgress = {
  stage?: 'detailed_cases' | 'case_names'
  reviewRound?: number
  issueCount?: number
  attemptId: string
  sequence: number
  concurrency: number
  status: 'running' | 'merging' | 'reviewing' | 'revising' | 'review_failed' | 'completed' | 'failed' | 'canceled'
  modules: ModuleAgentProgress[]
}

export type GenerationChainStage = {
  stage: string
  label: string
  order: number
  state: GenerationChainStageState
  continuationStage?: string | null
  upstreamStages: string[]
  blockedReason?: string
  errorMessage?: string
  failureRunId?: string
  reviewDraftAvailable?: boolean
  failedAt?: string | null
  activeRunId?: string
  casePreparation?: { phase: 'inputs' | 'library' | 'planning' | 'matching' | 'recovering'; sequence: number }
  moduleGeneration?: ModuleGenerationProgress | null
  interfaceCount?: number | null
}

export type GenerationChain = {
  kind: GenerationChainKind
  label: string
  configured: boolean
  candidateMode?: boolean
  taskId?: string
  runId?: string
  active?: boolean
  busy?: boolean
  updatedAt?: string | null
  pendingCandidateCount: number
  continuationError?: string
  stages: GenerationChainStage[]
}

export type GenerationChainOverview = { chains: GenerationChain[] }

export const generationChainApi = {
  overview: (requirementId: string) =>
    request<GenerationChainOverview>(`/v1/requirements/${requirementId}/generation`),
  chain: (requirementId: string, kind: GenerationChainKind) =>
    request<GenerationChain>(`/v1/requirements/${requirementId}/generation/${kind}`),
  uiSourceOptions: (requirementId: string) =>
    request<UiGenerationSourceOptions>(
      `/v1/requirements/${requirementId}/generation/ui/source-options`,
    ),
}
