import {
  getUiStepFieldMeta,
  requiresUiStepLocator,
  usesUiStepComparator,
  usesUiStepOperation
} from '@/features/ui-automation/config/stepConfig'
import type { UiTestStepFormValue } from '@/features/ui-automation/utils/uiTestCaseEditor'

/*
 * 步骤详情表单的展示推导：按关键字与已填值决定字段显隐、操作值标签和占位文案。
 */

export type UiStepRowView = {
  requiresLocator: boolean
  usesComparator: boolean
  showLocatorFields: boolean
  showOperationField: boolean
  showLocatorTypeField: boolean
  operationFieldLabel: string
  operationFieldPlaceholder: string
}

export function buildUiStepRowView(step?: UiTestStepFormValue): UiStepRowView {
  const keyword = step?.keyword?.trim() ?? ''
  const meta = getUiStepFieldMeta(keyword)
  const requiresLocator = requiresUiStepLocator(keyword)
  const usesComparator = usesUiStepComparator(keyword)
  const usesOperation = usesUiStepOperation(keyword)
  const showLocatorFields = requiresLocator || Boolean(step?.locatorType?.trim() || step?.locatorValue?.trim())
  const showOperationField = usesOperation || Boolean(step?.operationValue?.trim())
  const showLocatorTypeField = requiresLocator || Boolean(step?.locatorType?.trim())

  return {
    requiresLocator,
    usesComparator,
    showLocatorFields,
    showOperationField,
    showLocatorTypeField,
    operationFieldLabel: meta.operationLabel ? `操作值（${meta.operationLabel}）` : '操作值',
    operationFieldPlaceholder: meta.operationPlaceholder || '例如：tester',
  }
}
