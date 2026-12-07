type Provenance = {
  source: 'automatic' | 'manual'
  evidenceRefs: string[]
  note?: string | null
}

export type DependencyStep = Provenance & {
  stepId: string
  interfaceId: string
  recordVersion?: number | null
  definitionDigest?: string | null
  position?: { x: number; y: number } | null
}

export type DependencyRelation = Provenance & {
  dependencyId: string
  fromStepId: string
  toStepId: string
} & (
  | { kind: 'sequence' }
  | { kind: 'data'; binding?: { fromPointer: string; toPointer: string } | null }
  | { kind: 'state'; condition?: { pointer: string; equals: string | number | boolean; constraintId?: string | null } | null }
)

export type ScenarioInput = { name: string; stepId: string; toPointer: string }
export type DependencyScenario = {
  scenarioId: string
  title: string
  targetStepId: string | null
  steps: DependencyStep[]
  dependencies: DependencyRelation[]
  inputs: ScenarioInput[]
  businessReviews?: { stepId: string; constraintId: string; definitionDigest: string; note: string }[]
}

export type DependencyGraph = {
  schemaVersion: 'api_dependency_graph/1.0'
  scenarios: DependencyScenario[]
}

export type DependencyGap = {
  code: string
  detail: string
  stepId?: string | null
  dependencyId?: string | null
  field?: string | null
  constraintId?: string | null
  verificationMode?: 'runtime_state' | 'external_fact' | null
}
export type DependencyValidation = {
  scenarios: {
    scenarioId: string
    status: 'ready' | 'incomplete' | 'invalid'
    executionOrder: string[]
    gaps: DependencyGap[]
  }[]
}

export type ScenarioCollectionSource = { candidateId: string; contentToken: string; scenarioId: string }
export type ScenarioCollectionPreview = ScenarioCollectionSource & {
  title: string
  inputs: ScenarioInput[]
  items: {
    stepId: string
    interfaceId: string
    name: string
    step: DependencyStep
    request: { method: string; url: string; headers?: unknown; query?: unknown; body?: unknown; bodyType?: string }
    bindings: { name: string; target: string[]; valueType: string; external: boolean }[]
    extractRules: unknown[]
    assertRules: unknown[]
  }[]
}
export type ScenarioImportReceipt = { collectionId: string; importedCaseCount: number; replayed: boolean }
