import { expect, it } from 'vitest'
import type { DependencyGraph, DependencyScenario } from '../api/apiDependency.contract'
import { changeConnection, groupedRelations, interfaceRemovalImpact, relationKey, removeDependencyStep } from './dependencyGraph'

const scenario: DependencyScenario = {
  scenarioId: 'scenario', title: '任务详情', targetStepId: 'detail',
  steps: ['create', 'detail', 'follow-up'].map(stepId => ({
    stepId, interfaceId: 'same-interface', source: 'automatic', evidenceRefs: ['material:snapshot:block'],
  })),
  dependencies: [
    { dependencyId: 'sequence', fromStepId: 'create', toStepId: 'detail', kind: 'sequence', source: 'automatic', evidenceRefs: ['material:snapshot:block'] },
    { dependencyId: 'binding', fromStepId: 'create', toStepId: 'detail', kind: 'data', source: 'automatic', evidenceRefs: ['interface:source:digest'],
      binding: { fromPointer: '/data/id', toPointer: '/path/taskId' } },
  ],
  inputs: [{ name: 'taskName', stepId: 'create', toPointer: '/body/name' }],
}

it('groups visual relations, rejects invalid connectors, and preserves unrelated uses of the same interface', () => {
  expect(groupedRelations(scenario.dependencies).size).toBe(1)
  expect(changeConnection(scenario, 'detail', 'create').error).toContain('环路')
  expect(changeConnection(scenario, 'create', 'create').error).toContain('自身')
  expect(changeConnection(scenario, 'create', 'detail').error).toContain('已连接')
  expect(changeConnection(scenario, 'removed', 'detail').error).toContain('画布上')

  const rewired = changeConnection(scenario, 'create', 'follow-up', relationKey('create', 'detail')).scenario!
  expect(rewired.dependencies).toMatchObject([
    { dependencyId: 'sequence', toStepId: 'follow-up', source: 'manual', evidenceRefs: [] },
    { dependencyId: 'binding', toStepId: 'follow-up', source: 'manual', evidenceRefs: [], binding: { toPointer: '/path/taskId' } },
  ])
  expect(removeDependencyStep(rewired, 'create')).toMatchObject({
    targetStepId: 'detail', dependencies: [], inputs: [], steps: [{ stepId: 'detail' }, { stepId: 'follow-up' }],
  })
})

const removalGraph: DependencyGraph = {
  schemaVersion: 'api_dependency_graph/1.0',
  scenarios: [
    {
      scenarioId: 'first', title: '命中场景', targetStepId: 'second',
      steps: [
        { stepId: 'first-a', interfaceId: 'interface-a', source: 'manual', evidenceRefs: [] },
        { stepId: 'first-b', interfaceId: 'interface-a', source: 'manual', evidenceRefs: [] },
        { stepId: 'first-c', interfaceId: 'interface-b', source: 'manual', evidenceRefs: [] },
      ],
      dependencies: [
        { dependencyId: 'edge-a-a', fromStepId: 'first-a', toStepId: 'first-b', kind: 'sequence', source: 'manual', evidenceRefs: [] },
        { dependencyId: 'edge-a-b', fromStepId: 'first-b', toStepId: 'first-c', kind: 'data', source: 'manual', evidenceRefs: [] },
        { dependencyId: 'edge-b-out', fromStepId: 'first-c', toStepId: 'first-a', kind: 'state', source: 'manual', evidenceRefs: [], condition: null },
      ],
      inputs: [],
    },
    {
      scenarioId: 'second', title: '未命中场景', targetStepId: 'second-a',
      steps: [{ stepId: 'second-a', interfaceId: 'interface-b', source: 'manual', evidenceRefs: [] }],
      dependencies: [],
      inputs: [],
    },
  ],
}

it('projects only scenarios and steps that reference the removed interface', () => {
  const impact = interfaceRemovalImpact(removalGraph, 'interface-a', id => id === 'interface-a' ? 'A' : 'B')
  expect(impact).toEqual([{
    scenarioId: 'first',
    title: '命中场景',
    steps: [{ stepId: 'first-a', name: 'A' }, { stepId: 'first-b', name: 'A' }],
    edges: [
      { dependencyId: 'edge-a-a', name: 'A → A' },
      { dependencyId: 'edge-a-b', name: 'A → B' },
      { dependencyId: 'edge-b-out', name: 'B → A' },
    ],
  }])
  expect(interfaceRemovalImpact(removalGraph, 'interface-b', id => id)).toEqual([
    {
      scenarioId: 'first', title: '命中场景', steps: [{ stepId: 'first-c', name: 'interface-b' }],
      edges: [
        { dependencyId: 'edge-a-b', name: 'interface-a → interface-b' },
        { dependencyId: 'edge-b-out', name: 'interface-b → interface-a' },
      ],
    },
    { scenarioId: 'second', title: '未命中场景', steps: [{ stepId: 'second-a', name: 'interface-b' }], edges: [] },
  ])
  expect(interfaceRemovalImpact(removalGraph, 'missing', id => id)).toEqual([])
})
