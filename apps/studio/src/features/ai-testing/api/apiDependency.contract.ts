type Provenance = {
  source: 'automatic' | 'manual'
  evidenceRefs: string[]
  note?: string
}

export type DependencyStep = Provenance & {
  stepId: string
  interfaceId: string
  recordVersion?: number
  definitionDigest?: string
  position?: { x: number; y: number }
}

export type DependencyRelation = Provenance & {
  dependencyId: string
  fromStepId: string
  toStepId: string
} & (
  | { kind: 'sequence' }
  | { kind: 'data'; binding: { fromPointer: string; toPointer: string } }
  | { kind: 'state'; condition?: { pointer: string; equals: string | number | boolean | null } }
)

export type ScenarioInput = { name: string; stepId: string; toPointer: string }
export type DependencyScenario = {
  scenarioId: string
  title: string
  targetStepId: string | null
  steps: DependencyStep[]
  dependencies: DependencyRelation[]
  inputs: ScenarioInput[]
}

export type DependencyGraph = {
  schemaVersion: 'api_dependency_graph/1.0'
  scenarios: DependencyScenario[]
}

export type DependencyGap = { code: string; detail: string; stepId?: string | null; dependencyId?: string | null; field?: string | null }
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
    request: { method: string; url: string; headers?: unknown; query?: unknown; body?: unknown }
    extractRules: unknown[]
    assertRules: unknown[]
  }[]
}
export type ScenarioImportReceipt = { collectionId: string; importedCaseCount: number; replayed: boolean }
