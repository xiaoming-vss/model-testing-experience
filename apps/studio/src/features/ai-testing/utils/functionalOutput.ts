export function isJsonText(content?: string) {
  if (!content?.trim()) return false
  try {
    JSON.parse(content)
    return true
  } catch {
    return false
  }
}

export function toDisplayText(value: unknown) {
  if (value === undefined || value === null || value === '') return ''
  if (typeof value === 'string') return value.trim()
  if (typeof value === 'number' || typeof value === 'boolean') return String(value)
  if (value && typeof value === 'object' && !Array.isArray(value)) {
    const record = value as Record<string, unknown>
    const namedValue = record.case_name ?? record.test_point ?? record.name ?? record.title
    if (namedValue !== undefined && namedValue !== null && namedValue !== '') return toDisplayText(namedValue)
  }
  try {
    return JSON.stringify(value)
  } catch {
    return String(value)
  }
}

export type GeneratedTestCase = {
  sourceIndex: number
  raw: Record<string, unknown>
  moduleName: string
  displayName: string
  detailFields: Array<{ kind: string; key: string; label: string; value: string }>
}

type GeneratedCaseModuleGroup = {
  moduleName: string
  cases: GeneratedTestCase[]
}

const MODULE_FIELD_CANDIDATES = ['case_module', 'module', 'module_name', 'moduleName', 'group', 'category']

const NAME_FIELD_CANDIDATES = ['Case Title', 'case_title', 'case_name', 'name', 'title', 'caseName', 'test_point', 'testPoint', 'scenario', 'description']

const CASE_FIELDS = [
  { keys: NAME_FIELD_CANDIDATES, label: '用例名称' },
  { keys: ['case_type', 'caseType', 'type'], label: '用例类型' },
  { keys: ['priority'], label: '优先级' },
  { kind: 'precondition', keys: ['precondition', 'preconditions', 'preCondition'], label: '前置条件' },
  { kind: 'steps', keys: ['test_steps', 'steps', 'testSteps', 'operation'], label: '测试步骤' },
  { kind: 'expected', keys: ['expected_results', 'expectedResult', 'expectedResults', 'expected_result'], label: '预期结果' },
]

function pickFirstField(record: Record<string, unknown>, candidates: string[]): string {
  for (const key of candidates) {
    const val = toDisplayText(record[key])
    if (val) return val
  }
  return ''
}

function caseFields(record: Record<string, unknown>) {
  return CASE_FIELDS.flatMap(({ keys, label, kind }) => {
    const key = keys.find(k => toDisplayText(record[k])) ?? keys.find(k => k in record)
    return key ? [{ key, label, kind }] : []
  })
}

export function getGeneratedCaseEditableFields(testCase: GeneratedTestCase) {
  return caseFields(testCase.raw).filter(({ key }) => {
    const value = testCase.raw[key]
    return typeof value === 'string' || (Array.isArray(value) && value.every(item => typeof item === 'string'))
  })
}

export function parseGeneratedCases(content?: string): GeneratedCaseModuleGroup[] {
  if (!content?.trim()) return []
  try {
    const parsed = JSON.parse(content)
    const rawCases: unknown[] = Array.isArray(parsed)
      ? parsed
      : parsed && typeof parsed === 'object' && Array.isArray((parsed as Record<string, unknown>).cases)
        ? (parsed as Record<string, unknown>).cases as unknown[]
        : []
    if (rawCases.length === 0) return []

    const moduleMap = new Map<string, GeneratedTestCase[]>()
    rawCases.forEach((item, sourceIndex) => {
      if (!item || typeof item !== 'object') {
        const group = moduleMap.get('未分组') ?? []
        group.push({ sourceIndex, raw: {}, moduleName: '未分组', displayName: toDisplayText(item) || '未命名用例', detailFields: [] })
        moduleMap.set('未分组', group)
        return
      }
      const record = item as Record<string, unknown>
      const moduleName = pickFirstField(record, MODULE_FIELD_CANDIDATES) || '未分组'
      const displayName = pickFirstField(record, NAME_FIELD_CANDIDATES) || '未命名用例'

      const detailFields = caseFields(record).flatMap(({ kind, key, label }) =>
        kind ? [{ kind, key, label, value: toDisplayText(record[key]) }] : [],
      )

      const testCase: GeneratedTestCase = { sourceIndex, raw: record, moduleName, displayName, detailFields }
      const group = moduleMap.get(moduleName) ?? []
      group.push(testCase)
      moduleMap.set(moduleName, group)
    })

    return [...moduleMap.entries()].map(([moduleName, cases]) => ({ moduleName, cases }))
  } catch {
    return []
  }
}

export function parseRequirementAnalysisContent(content: string): Record<string, unknown> | null {
  if (!content.trim()) return null

  try {
    const parsed = JSON.parse(content)
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return null
    if (parsed.artifactType !== 'test_scope_impact_risk' || parsed.schemaVersion !== '2.0') return null
    if (!['testObjects', 'impactAreas', 'risks', 'nonTestableBlocks', 'openQuestions'].every((key) => Array.isArray(parsed[key]))) return null
    return parsed as Record<string, unknown>
  } catch {
    return null
  }
}
