import { randomId } from '@/shared/utils/crypto'
import type { DependencyRelation, DependencyScenario } from '../api/apiDependency.contract'
import type { DependencyGraph } from '../api/apiDependency.contract'

export function relationKey(from: string, to: string) {
  return JSON.stringify([from, to])
}

export function groupedRelations(relations: DependencyRelation[]) {
  const groups = new Map<string, DependencyRelation[]>()
  for (const relation of relations) {
    const key = relationKey(relation.fromStepId, relation.toStepId)
    const group = groups.get(key)
    if (group) group.push(relation)
    else groups.set(key, [relation])
  }
  return groups
}

export function orderedDependencySteps(scenario: DependencyScenario) {
  const remaining = new Map(scenario.steps.map(step => [step.stepId, step]))
  const predecessors = new Map<string, Set<string>>()
  for (const { fromStepId, toStepId } of scenario.dependencies) {
    const incoming = predecessors.get(toStepId) ?? new Set<string>()
    incoming.add(fromStepId)
    predecessors.set(toStepId, incoming)
  }
  const ordered = []
  while (remaining.size) {
    const next = [...remaining.values()].find(step => [...(predecessors.get(step.stepId) ?? [])].every(id => !remaining.has(id)))
    if (!next) return [...ordered, ...remaining.values()]
    remaining.delete(next.stepId)
    ordered.push(next)
  }
  return ordered
}

export function dependencyConnectionError(scenario: DependencyScenario, from: string, to: string, exclude?: string) {
  if (!scenario.steps.some(step => step.stepId === from) || !scenario.steps.some(step => step.stepId === to)) return '请选择画布上的步骤。'
  if (from === to) return '步骤不能连接自身。'
  const edges = scenario.dependencies.filter(edge => relationKey(edge.fromStepId, edge.toStepId) !== exclude)
  if (edges.some(edge => edge.fromStepId === from && edge.toStepId === to)) return '这两个端点已连接，可在原连线上添加字段或状态条件。'
  const visited = new Set<string>()
  const queue = [to]
  for (const current of queue) {
    if (current === from) return '这条连线会形成环路。'
    if (visited.has(current)) continue
    visited.add(current)
    for (const edge of edges) if (edge.fromStepId === current) queue.push(edge.toStepId)
  }
}

export function changeConnection(scenario: DependencyScenario, from: string, to: string, previous?: string) {
  const error = dependencyConnectionError(scenario, from, to, previous)
  if (error) return { error }
  const key = relationKey(from, to)
  if (key === previous) return { key, scenario }
  const dependencies: DependencyRelation[] = previous
    ? scenario.dependencies.map(edge => relationKey(edge.fromStepId, edge.toStepId) === previous
      ? { ...edge, fromStepId: from, toStepId: to, source: 'manual', evidenceRefs: [] }
      : edge)
    : [...scenario.dependencies, { dependencyId: randomId(), fromStepId: from, toStepId: to, kind: 'sequence', source: 'manual', evidenceRefs: [] }]
  return { key, scenario: { ...scenario, dependencies } }
}

export function removeDependencyStep(scenario: DependencyScenario, stepId: string): DependencyScenario {
  return {
    ...scenario,
    targetStepId: scenario.targetStepId === stepId ? null : scenario.targetStepId,
    steps: scenario.steps.filter(step => step.stepId !== stepId),
    dependencies: scenario.dependencies.filter(edge => edge.fromStepId !== stepId && edge.toStepId !== stepId),
    inputs: scenario.inputs.filter(input => input.stepId !== stepId),
  }
}

export const relationKindLabel = { sequence: '执行顺序', data: '字段绑定', state: '状态前置' }

export type InterfaceRemovalImpact = {
  scenarioId: string
  title: string
  steps: { stepId: string; name: string }[]
  edges: { dependencyId: string; name: string }[]
}

/** Project the scenes, steps and edges that a config-level interface removal would clear. */
export function interfaceRemovalImpact(
  graph: DependencyGraph,
  interfaceId: string,
  nameOf: (id: string) => string,
): InterfaceRemovalImpact[] {
  return graph.scenarios.flatMap(scenario => {
    const steps = scenario.steps.filter(step => step.interfaceId === interfaceId)
    if (!steps.length) return []
    const stepIds = new Set(steps.map(step => step.stepId))
    const stepName = (stepId: string) => {
      const step = scenario.steps.find(item => item.stepId === stepId)
      return step ? nameOf(step.interfaceId) : stepId
    }
    return [{
      scenarioId: scenario.scenarioId,
      title: scenario.title,
      steps: steps.map(step => ({ stepId: step.stepId, name: nameOf(step.interfaceId) })),
      edges: scenario.dependencies
        .filter(edge => stepIds.has(edge.fromStepId) || stepIds.has(edge.toStepId))
        .map(edge => ({ dependencyId: edge.dependencyId, name: `${stepName(edge.fromStepId)} → ${stepName(edge.toStepId)}` })),
    }]
  })
}
