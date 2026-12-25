import { describe, expect, it } from 'vitest'
import { buildGeneratedCasesModel, readGeneratedCaseHistory } from './generatedCasesModel'

const content = JSON.stringify({
  cases: [
    { case_id: 'case-a', case_module: '清洗核验', case_type: '功能测试', case_title: '验证保存' },
    { case_id: 'case-b', case_module: '清洗核验', case_type: '功能测试', case_title: '验证取消' },
    { case_id: 'case-c', case_module: '清洗核验', case_type: '异常测试', case_title: '验证失败' },
    { case_id: 'case-d', case_module: '数据切片', case_title: '验证切片' },
  ],
})

describe('generatedCasesModel', () => {
  it('按模块和用例类型建立索引，保留源序号作为稳定 key', () => {
    const model = buildGeneratedCasesModel(content)!
    expect(model.modules).toHaveLength(2)
    expect(model.modules[0].scenes.map(scene => scene.title)).toEqual(['功能测试', '异常测试'])
    expect(model.modules[0].scenes[0].cases.map(entry => entry.testCase.displayName)).toEqual(['验证保存', '验证取消'])
    expect(model.modules[1].scenes[0].title).toBe('未分类用例')
    expect(model.entries.map(entry => entry.key)).toEqual(['清洗核验:0', '清洗核验:1', '清洗核验:2', '数据切片:3'])
    expect(model.sceneByEntryKey.get('清洗核验:2')?.title).toBe('异常测试')
    expect(model.moduleByEntryKey.get('数据切片:3')?.title).toBe('数据切片')
  })

  it('按原始序号匹配入库记录，模块分组不改变导入键', () => {
    const data = JSON.parse(content)
    data.cases[1].case_module = '数据切片'
    const model = buildGeneratedCasesModel(JSON.stringify(data), 'all', new Set(['new:1']))!
    expect(model.entries.map(entry => entry.importKey)).toEqual(['new:0', 'new:2', 'new:1', 'new:3'])
    expect(model.entries[2]).toMatchObject({ imported: true, status: '已导入' })
    expect(model.entries[1].imported).toBe(false)
    expect(model.entries[1].status).toBeUndefined()
  })

  it('只投影标准详情字段，保留来源对象供候选编辑保存', () => {
    const data = JSON.parse(content)
    Object.assign(data.cases[0], { sourcePoints: [{ pointId: 'P1' }], test_steps: ['1. 保存'], extra: '隐藏' })
    const model = buildGeneratedCasesModel(JSON.stringify(data))!
    expect(model.entries[0].testCase.raw).toEqual(data.cases[0])
    expect(model.entries[0].testCase.detailFields.map(field => field.key)).toEqual(['test_steps'])
  })

  it('无效或空产物返回空模型', () => {
    expect(buildGeneratedCasesModel('')).toBeNull()
    expect(buildGeneratedCasesModel('{}')).toBeNull()
    expect(buildGeneratedCasesModel(JSON.stringify({ cases: [] }))).toBeNull()
  })

  it('读取产物里的历史用例结论，没有时返回 null', () => {
    const findings = [{ caseId: 'old-1', decision: 'reuse' }]
    expect(readGeneratedCaseHistory(JSON.stringify({ cases: [], historicalCaseFindings: findings }))).toEqual(findings)
    expect(readGeneratedCaseHistory(content)).toBeNull()
    expect(readGeneratedCaseHistory('not json')).toBeNull()
  })

  it('旧版无快照的历史结论仅可阅读，有快照的复用项可导入', () => {
    const finding = { caseId: 'C1', decision: 'reuse' }
    expect(buildGeneratedCasesModel(JSON.stringify({ cases: [], historicalCaseFindings: [finding] }))).toBeNull()
    const data = { cases: [], historicalCaseFindings: [{ ...finding, original: { title: '登录' } }] }
    expect(buildGeneratedCasesModel(JSON.stringify(data))?.entries[0].importKey).toBe('history:C1')
  })
})
