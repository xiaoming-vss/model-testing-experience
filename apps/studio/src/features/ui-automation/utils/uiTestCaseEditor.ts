import type { UiStepSaveRule, UiTestCase } from '@/services/api'
import { compareByOrderNo } from '@/shared/utils/order'
import { formatOptionalValue, prettyPrintValue } from '@/shared/utils/value'
import { requiresUiStepLocator, usesUiStepComparator, usesUiStepOperation } from '../config/stepConfig'

export type UiTestStepFormValue = {
  orderNo?: number
  stepName?: string
  keyword?: string
  locatorType?: string
  locatorValue?: string
  operationValue?: string
  expectValue?: string
  comparator?: string
  timeoutMs?: number
  continueOnFailure?: boolean
  enabled?: boolean
  description?: string
  saveTo?: UiStepSaveRule[]
  testDataFile?: { fileId: string; filename?: string; testDataVersion?: number }
}

/** 后置提取的白名单规范化：空规则保留在表单里，序列化时丢弃。 */
export function normalizeSaveRule(rule: Partial<UiStepSaveRule>): UiStepSaveRule {
  const source = rule.source === 'value' || rule.source === 'attribute' || rule.source === 'url'
    ? rule.source
    : 'text'
  const normalized: UiStepSaveRule = {
    name: (rule.name ?? '').trim(),
    source,
  }
  if (source !== 'url') {
    if (rule.locatorType?.trim()) normalized.locatorType = rule.locatorType.trim()
    if (rule.locatorValue?.trim()) normalized.locatorValue = rule.locatorValue.trim()
  }
  if (source === 'attribute' && rule.attribute?.trim()) normalized.attribute = rule.attribute.trim()
  if (rule.defaultValue !== undefined) normalized.defaultValue = rule.defaultValue
  if (rule.trim === false) normalized.trim = false
  return normalized
}

export type UiTestCaseFormValues = {
  name: string
  module: string
  softwareRepositoryId?: string | null
  requirementId?: string | null
  steps: UiTestStepFormValue[]
}

function normalizeOperationValue(step: Partial<UiTestStepFormValue>, legacyOperationValue: string | undefined) {
  // 导入 YAML 允许 sleep / assert_visible / assert_hidden 的 operationValue 直接写毫秒数，
  // 表单统一按字符串回显，避免对数字调用 trim() 抛错后整条用例被当成空步骤。
  const rawValue: unknown = step.operationValue
  const value = typeof rawValue === 'number' ? String(rawValue) : rawValue
  if (typeof value === 'string' && value.trim()) return value
  return legacyOperationValue ?? (typeof value === 'string' ? value : '')
}

function normalizeStepValue(step: Partial<UiTestStepFormValue>, index: number): UiTestStepFormValue {
  const orderNo = typeof step.orderNo === 'number' && Number.isFinite(step.orderNo) ? step.orderNo : index + 1
  const keyword = step.keyword ?? ''
  const legacyOperationValue = ['wait_text', 'assert_text', 'assert_url'].includes(keyword)
    ? step.expectValue
    : ['assert_visible', 'assert_hidden'].includes(keyword) && typeof step.timeoutMs === 'number'
      ? String(step.timeoutMs)
      : undefined
  const operationValue = normalizeOperationValue(step, legacyOperationValue)

  return {
    orderNo,
    stepName: step.stepName ?? '',
    keyword,
    locatorType: step.locatorType ?? '',
    locatorValue: step.locatorValue ?? '',
    operationValue,
    expectValue: step.expectValue ?? '',
    comparator: step.comparator ?? '',
    timeoutMs: typeof step.timeoutMs === 'number' && Number.isFinite(step.timeoutMs) ? step.timeoutMs : undefined,
    continueOnFailure: Boolean(step.continueOnFailure),
    enabled: step.enabled ?? true,
    description: step.description ?? '',
    saveTo: Array.isArray(step.saveTo) ? step.saveTo.map(normalizeSaveRule) : undefined,
    ...(step.testDataFile ? { testDataFile: step.testDataFile } : {}),
  }
}

export function parseStepsJson(value?: UiTestCase['stepsJson'] | string) {
  if (!value) return []

  try {
    const parsed = typeof value === 'string' ? JSON.parse(value) as unknown : value
    if (!Array.isArray(parsed)) return []

    return parsed
      .map((item, index) => normalizeStepValue((item ?? {}) as Partial<UiTestStepFormValue>, index))
      .sort(compareByOrderNo)
  } catch {
    return []
  }
}

function hasMeaningfulStepContent(step: UiTestStepFormValue) {
  return Boolean(
    step.stepName?.trim() ||
      step.keyword?.trim() ||
      step.locatorType?.trim() ||
      step.locatorValue?.trim() ||
      step.operationValue?.trim() ||
      step.comparator?.trim() ||
      step.expectValue?.trim() ||
      step.timeoutMs,
  )
}

export function serializeSteps(steps?: UiTestStepFormValue[]) {
  const normalizedSteps = (steps ?? [])
    .map((step, index) => normalizeStepValue(step ?? {}, index))
    .filter(hasMeaningfulStepContent)
    .map((step, index) => ({
      orderNo: index + 1,
      ...(step.stepName?.trim() ? { stepName: step.stepName.trim() } : {}),
      ...(step.keyword?.trim() ? { keyword: step.keyword.trim() } : {}),
      ...(requiresUiStepLocator(step.keyword?.trim()) && step.locatorType?.trim() ? { locatorType: step.locatorType.trim() } : {}),
      ...(requiresUiStepLocator(step.keyword?.trim()) && step.locatorValue?.trim() ? { locatorValue: step.locatorValue.trim() } : {}),
      ...(usesUiStepOperation(step.keyword?.trim()) && step.operationValue?.trim() ? { operationValue: step.operationValue.trim() } : {}),
      ...(usesUiStepComparator(step.keyword?.trim()) && step.comparator?.trim() ? { comparator: step.comparator.trim() } : {}),
      ...(step.keyword === 'upload_file' && step.testDataFile?.fileId ? { testDataFile: { fileId: step.testDataFile.fileId } } : {}),
      ...buildSaveToPayload(step.saveTo),
      continueOnFailure: Boolean(step.continueOnFailure),
      enabled: step.enabled ?? true,
    }))

  return normalizedSteps
}

function buildSaveToPayload(saveTo?: UiStepSaveRule[]) {
  const rules = (saveTo ?? [])
    .map(normalizeSaveRule)
    .filter((rule) => rule.name)
  return rules.length > 0 ? { saveTo: rules } : {}
}

export { formatOptionalValue, prettyPrintValue }
