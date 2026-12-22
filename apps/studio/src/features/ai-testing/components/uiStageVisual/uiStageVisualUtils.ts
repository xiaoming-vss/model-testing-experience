import { parseJsonRecord, toRecord, toRecordArray } from '@/shared/utils/value'
import { parseUiCaseCandidate, type UiCandidateStepView } from '../../utils/uiCaseCandidate'

export type DesignAction = {
  actionId: string
  operation: string
  target: string
  value: string
  status: string
  reason: string
  sourceQuote: string
}

export type DesignExpectation = {
  expectationId: string
  assertion: string
  target: string
  value: string
  status: string
  reason: string
  sourceQuote: string
}

export type DesignStep = {
  sourceStepNo: number
  sourceAction: string
  actions: DesignAction[]
  expectations: DesignExpectation[]
}

export type DesignCase = {
  caseId: string
  name: string
  goal: string
  sourceTitle: string
  coverage: string
  preconditions: string[]
  limitations: string[]
  steps: DesignStep[]
}

export type DesignData = {
  cases: DesignCase[]
  assertions: string[]
  operations: string[]
}

export type YamlMissing = {
  fields: string[]
  operation: string
  target: string
  value: string
  reason: string
}

export type YamlStep = {
  orderNo: number
  name: string
  keyword: string
  locatorType: string
  locatorValue: string
  operationValue: string
  missing: YamlMissing[]
}

export type YamlCase = {
  name: string
  enabled: boolean
  steps: YamlStep[]
  missingSteps: number
  completionIssues: string[]
}

export function asArray(value: unknown): unknown[] {
  return Array.isArray(value) ? value : []
}

export function asString(value: unknown): string {
  if (typeof value === 'string') return value
  if (value === null || value === undefined) return ''
  if (typeof value === 'number' || typeof value === 'boolean') return String(value)
  return ''
}

export function asNumber(value: unknown, fallback = 0): number {
  if (typeof value === 'number' && Number.isFinite(value)) return value
  if (typeof value === 'string' && value.trim() && Number.isFinite(Number(value))) return Number(value)
  return fallback
}

export function parseDesign(raw: string): DesignData | null {
  const parsed = parseJsonRecord(raw)
  if (!parsed) return null

  const cases = toRecordArray(parsed.cases).flatMap((candidate, index) => {
    const caseId = asString(candidate.caseId) || `case-${index + 1}`
    const steps = toRecordArray(candidate.steps).map((step, stepIndex) => ({
      sourceStepNo: asNumber(step.sourceStepNo, stepIndex + 1),
      sourceAction: asString(step.sourceAction),
      actions: toRecordArray(step.actions).map((action, actionIndex) => ({
        actionId: asString(action.actionId) || `A${stepIndex + 1}-${actionIndex + 1}`,
        operation: asString(action.operation) || '操作',
        target: asString(action.target),
        value: asString(action.value),
        status: asString(action.status) || 'included',
        reason: asString(action.reason),
        sourceQuote: asString(action.sourceQuote),
      })),
      expectations: toRecordArray(step.expectations).map((expectation, expectationIndex) => ({
        expectationId: asString(expectation.expectationId) || `E${stepIndex + 1}-${expectationIndex + 1}`,
        assertion: asString(expectation.assertion) || '断言',
        target: asString(expectation.target),
        value: asString(expectation.value),
        status: asString(expectation.status) || 'included',
        reason: asString(expectation.reason),
        sourceQuote: asString(expectation.sourceQuote),
      })),
    }))
    return [{
      caseId,
      name: asString(candidate.name) || `UI 场景 ${index + 1}`,
      goal: asString(candidate.goal),
      sourceTitle: asString(candidate.sourceTitle),
      coverage: asString(candidate.coverage) || 'partial',
      preconditions: asArray(candidate.preconditions).map(asString).filter(Boolean),
      limitations: asArray(candidate.limitations).map(asString).filter(Boolean),
      steps,
    }]
  })

  const capabilities = toRecord(parsed.capabilities)
  return {
    cases,
    assertions: asArray(capabilities?.assertions).map(asString).filter(Boolean),
    operations: asArray(capabilities?.operations).map(asString).filter(Boolean),
  }
}

function normalizeMissing(value: unknown): YamlMissing[] {
  return toRecordArray(value).flatMap((entry) => {
    const reason = asString(entry.reason)
    const fields = asArray(entry.fields).map(asString).filter(Boolean)
    if (!reason && fields.length === 0) return []
    return [{
      fields,
      operation: asString(entry.operation),
      target: asString(entry.target),
      value: asString(entry.value),
      reason,
    }]
  })
}

function yamlStep(step: UiCandidateStepView): YamlStep {
  const missing = normalizeMissing(step.extraFields.missingFields)
  const bindings = toRecord(step.extraFields.dataBindings)
  const unresolved = bindings ? Object.keys(bindings).filter(field => step[field as keyof UiCandidateStepView] == null) : []
  if (unresolved.length) missing.push({ fields: unresolved, operation: '补充关联数据', target: '关联测试数据', value: '', reason: '关联数据尚未提供，请核对 YAML 中的 dataRequirements 与 dataBindings。' })
  return {
    orderNo: asNumber(step.orderNo),
    name: asString(step.stepName) || '未命名步骤',
    keyword: asString(step.keyword) || 'step',
    locatorType: asString(step.locatorType),
    locatorValue: asString(step.locatorValue),
    operationValue: asString(step.operationValue),
    missing,
  }
}

export function parseYaml(raw: string): { cases: YamlCase[]; error?: string } {
  const parsed = parseUiCaseCandidate(raw)
  if (parsed.error) return { cases: [], error: parsed.error }
  const cases = parsed.cases.map((candidate, index) => {
    const steps = candidate.steps.map(yamlStep)
    const requirements = toRecordArray(candidate.extraFields.dataRequirements)
    const completionIssues = requirements.filter(item => {
      const fields = toRecord(item.fields) ?? {}
      return Object.values(fields).some(field => toRecord(field)?.value == null)
        || (asArray(item.conditions).length > 0 && item.confirmed !== true)
    }).map(item => `待补数据或准备条件：${asString(item.title)}`)
    completionIssues.push(...toRecordArray(candidate.extraFields.designConflicts)
      .map(item => `设计冲突：${asString(item.reason)}`))
    return {
      name: candidate.name || `UI 用例 ${index + 1}`,
      enabled: candidate.enabled ?? true,
      steps,
      missingSteps: steps.filter(step => step.missing.length > 0).length,
      completionIssues,
    }
  })
  return { cases }
}

export function isExcludedStatus(status: string): boolean {
  return status === 'excluded'
}

export function stepHasExcluded(step: DesignStep): boolean {
  return step.actions.some(action => isExcludedStatus(action.status))
    || step.expectations.some(expectation => isExcludedStatus(expectation.status))
}
