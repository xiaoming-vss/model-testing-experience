export const uiTestKeywordOptions = [
  { label: 'open · 打开页面', value: 'open' },
  { label: 'reload · 刷新页面', value: 'reload' },
  { label: 'click · 点击元素', value: 'click' },
  { label: 'dblclick · 双击元素', value: 'dblclick' },
  { label: 'input · 输入内容', value: 'input' },
  { label: 'upload_file · 上传文件', value: 'upload_file' },
  { label: 'clear · 清空输入框', value: 'clear' },
  { label: 'press · 按键', value: 'press' },
  { label: 'wait_text · 等待文本出现', value: 'wait_text' },
  { label: 'assert_text · 断言元素文本', value: 'assert_text' },
  { label: 'assert_visible · 断言元素可见', value: 'assert_visible' },
  { label: 'assert_hidden · 断言元素不可见/不存在', value: 'assert_hidden' },
  { label: 'assert_url · 断言当前 URL', value: 'assert_url' },
  { label: 'screenshot · 截图', value: 'screenshot' },
  { label: 'sleep · 固定等待', value: 'sleep' },
]

export const uiTestLocatorTypeOptions = [
  { label: 'css', value: 'css' },
  { label: 'xpath', value: 'xpath' },
  { label: 'text', value: 'text' },
  { label: 'placeholder', value: 'placeholder' },
  { label: 'label', value: 'label' },
  { label: 'test_id', value: 'test_id' },
  { label: 'testid', value: 'testid' },
  { label: 'role', value: 'role' },
]

export const uiTestComparatorOptions = [
  { label: 'contains', value: 'contains' },
  { label: 'eq', value: 'eq' },
]

export const uiStepSaveSourceOptions = [
  { label: '文本', value: 'text' },
  { label: '输入值', value: 'value' },
  { label: '属性', value: 'attribute' },
  { label: '当前地址', value: 'url' },
]

const uiTemplateTokenPattern = /\{\{.*?\}\}/

/** open 的页面 URL 允许完整 URL，或含 {{变量}} 的模板（运行时再拼成完整地址）。 */
export function isValidUiOpenUrl(value: string | undefined) {
  const trimmed = value?.trim()
  if (!trimmed) return false
  if (uiTemplateTokenPattern.test(trimmed)) return true
  return /^https?:\/\//i.test(trimmed)
}

/** sleep / assert_visible / assert_hidden 的毫秒数允许直接填数字，或含 {{变量}} 的模板。 */
export function isValidUiIntegerOrVariable(value: string | undefined) {
  const trimmed = value?.trim()
  if (!trimmed) return false
  return /^\d+$/.test(trimmed) || uiTemplateTokenPattern.test(trimmed)
}

const uiTestKeywords = new Set(uiTestKeywordOptions.map((item) => item.value))
const uiTestLocatorTypes = new Set(uiTestLocatorTypeOptions.map((item) => item.value))
const uiTestComparators = new Set(uiTestComparatorOptions.map((item) => item.value))

const uiStepOperationKeywords = new Set([
  'open',
  'input',
  'press',
  'wait_text',
  'assert_text',
  'assert_visible',
  'assert_hidden',
  'assert_url',
  'sleep',
])

const uiStepLocatorRequiredKeywords = new Set([
  'click',
  'dblclick',
  'input',
  'upload_file',
  'clear',
  'press',
  'wait_text',
  'assert_text',
  'assert_visible',
  'assert_hidden',
])

const uiStepComparatorKeywords = new Set(['assert_text', 'assert_url'])

type UiStepFieldMeta = {
  operationLabel?: string
  operationPlaceholder?: string
}

const uiStepFieldMetaMap: Record<string, UiStepFieldMeta> = {
  open: {
    operationLabel: '页面 URL',
    operationPlaceholder: '例如：https://test.example.com/login 或 {{baseUrl}}/login',
  },
  input: {
    operationLabel: '输入值',
    operationPlaceholder: '例如：tester',
  },
  press: {
    operationLabel: '按键名',
    operationPlaceholder: '例如：Enter、Control+A',
  },
  wait_text: {
    operationLabel: '等待文本',
    operationPlaceholder: '例如：登录成功',
  },
  assert_text: {
    operationLabel: '期望文本',
    operationPlaceholder: '例如：登录成功',
  },
  assert_visible: {
    operationLabel: '超时时间(ms)',
    operationPlaceholder: '例如：3000',
  },
  assert_hidden: {
    operationLabel: '超时时间(ms)',
    operationPlaceholder: '例如：3000',
  },
  assert_url: {
    operationLabel: '期望 URL',
    operationPlaceholder: '例如：https://test.example.com/dashboard',
  },
  sleep: {
    operationLabel: '等待时长(ms)',
    operationPlaceholder: '例如：1000',
  },
}

export type UiSuiteRunReportView = 'items' | 'snapshot'

export const uiSuiteRunReportViewOptions: Array<{ label: string; value: UiSuiteRunReportView }> = [
  { label: '用例明细', value: 'items' },
  { label: '运行快照', value: 'snapshot' },
]

export function getUiStepFieldMeta(keyword?: string) {
  return (keyword ? uiStepFieldMetaMap[keyword] : undefined) ?? {}
}

export function isValidUiStepKeyword(keyword?: string) {
  return Boolean(keyword && uiTestKeywords.has(keyword))
}

export function isValidUiStepLocatorType(locatorType?: string) {
  return Boolean(locatorType && uiTestLocatorTypes.has(locatorType))
}

export function isValidUiStepComparator(comparator?: string) {
  return Boolean(comparator && uiTestComparators.has(comparator))
}

export function requiresUiStepLocator(keyword?: string) {
  return Boolean(keyword && uiStepLocatorRequiredKeywords.has(keyword))
}

export function usesUiStepComparator(keyword?: string) {
  return Boolean(keyword && uiStepComparatorKeywords.has(keyword))
}

export function usesUiStepOperation(keyword?: string) {
  return Boolean(keyword && uiStepOperationKeywords.has(keyword))
}
