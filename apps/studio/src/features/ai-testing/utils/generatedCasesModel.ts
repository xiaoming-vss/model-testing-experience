import { parseJsonRecord, toRecordArray } from '@/shared/utils/value'
import { evidenceLabels, type Evidence } from './functionalDraft'
import { historyRows, type ChangeKind } from './functionChanges'
import { parseGeneratedCases, toDisplayText, type GeneratedTestCase } from './functionalOutput'

export function readGeneratedCaseHistory(content: string) {
  const value = parseJsonRecord(content)?.historicalCaseFindings
  return Array.isArray(value) ? toRecordArray(value) : null
}

export type GeneratedCaseEntry = {
  /** 稳定值，沿用旧的「模块名:源序号」约定，避免外部选中状态失效。 */
  key: string
  importKey: string
  changeType: ChangeKind
  imported: boolean
  status?: '已导入'
  finding?: ReturnType<typeof historyRows>[number]
  assertions: string[]
  testCase: GeneratedTestCase
  moduleName: string
  caseType: string
}

type GeneratedCaseScene = {
  id: string
  title: string
  cases: GeneratedCaseEntry[]
}

type GeneratedCaseModule = {
  id: string
  title: string
  scenes: GeneratedCaseScene[]
  entries: GeneratedCaseEntry[]
}

export type GeneratedCasesModel = {
  entries: GeneratedCaseEntry[]
  modules: GeneratedCaseModule[]
  entryByKey: Map<string, GeneratedCaseEntry>
  moduleByEntryKey: Map<string, GeneratedCaseModule>
  sceneByEntryKey: Map<string, GeneratedCaseScene>
}

function caseTypeOf(testCase: GeneratedTestCase) {
  return toDisplayText(testCase.raw.case_type) || toDisplayText(testCase.raw.caseType)
    || toDisplayText(testCase.raw.type) || '未分类用例'
}

export function buildGeneratedCasesModel(content: string, filter: ChangeKind | 'all' = 'all', importedKeys?: ReadonlySet<string>): GeneratedCasesModel | null {
  const parsed = parseJsonRecord(content)
  const byCase = new Map<string, string[]>()
  for (const row of toRecordArray(parsed?.assertionEvidence) as Evidence[]) {
    const add = (id: string, step?: number) => {
      const lines = byCase.get(id) ?? []
      lines.push([evidenceLabels[row.status], step && `步骤 ${step}`, row.check].filter(Boolean).join(' · '))
      byCase.set(id, lines)
    }
    if (row.historicalCaseId) add(row.historicalCaseId)
    for (const link of row.evidence) add(link.caseId, link.step)
  }
  const history = historyRows(parsed)
  const cases = Array.isArray(parsed?.cases) ? parsed.cases : []
  const groups = parseGeneratedCases(history.length ? JSON.stringify([...cases, ...history.map(item => item.raw)]) : content)
  if (!groups.length) return null

  const entries: GeneratedCaseEntry[] = []
  const modules: GeneratedCaseModule[] = groups.map((group, moduleIndex) => ({
    id: `module-${moduleIndex}`,
    title: group.moduleName,
    scenes: [],
    entries: [],
  }))
  const entryByKey = new Map<string, GeneratedCaseEntry>()
  const moduleByEntryKey = new Map<string, GeneratedCaseModule>()
  const sceneByEntryKey = new Map<string, GeneratedCaseScene>()

  groups.forEach((group, moduleIndex) => {
    const module = modules[moduleIndex]
    group.cases.forEach((testCase) => {
      const finding = history[testCase.sourceIndex - cases.length]
      const changeType = finding?.decision ?? 'new'
      if (filter !== 'all' && changeType !== filter) return
      const importKey = finding ? 'history:' + finding.original.caseId : 'new:' + testCase.sourceIndex
      const imported = importedKeys?.has(importKey) ?? false
      const caseType = caseTypeOf(testCase)
      const entry: GeneratedCaseEntry = {
        importKey, imported, status: imported ? '已导入' : undefined, changeType, finding,
        assertions: byCase.get(toDisplayText(finding?.original.caseId ?? testCase.raw.case_id)) ?? [],
        key: finding ? importKey : `${group.moduleName}:${testCase.sourceIndex}`,
        testCase,
        moduleName: group.moduleName,
        caseType,
      }
      let scene = module.scenes.find(item => item.title === caseType)
      if (!scene) {
        scene = { id: `${module.id}-scene-${module.scenes.length}`, title: caseType, cases: [] }
        module.scenes.push(scene)
      }
      module.entries.push(entry)
      scene.cases.push(entry)
      entries.push(entry)
      entryByKey.set(entry.key, entry)
      moduleByEntryKey.set(entry.key, module)
      sceneByEntryKey.set(entry.key, scene)
    })
  })

  return { entries, modules: modules.filter(group => group.entries.length), entryByKey, moduleByEntryKey, sceneByEntryKey }
}
