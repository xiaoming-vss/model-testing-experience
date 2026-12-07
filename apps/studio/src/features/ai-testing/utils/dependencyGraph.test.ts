import { expect, it } from 'vitest'
import type { DependencyScenario } from '../api/apiDependency.contract'
import { changeConnection, groupedRelations, relationKey, removeDependencyStep } from './dependencyGraph'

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
