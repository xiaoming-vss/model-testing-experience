import { expect, it } from 'vitest'
import { parse, stringify } from 'yaml'
import { apiCandidateCaseYaml, apiCaseScenario, groupApiCandidateCases } from './apiCandidateReview'
import { normalizeApiConfigCases } from './apiConfigDiagram'

it('只按相同方法路径或有唯一用例序号映射的接口记录归组', () => {
  const rows = [
    { orderNo: 1, name: '任务-正向-全参数', method: 'get', urlTemplate: '/task/{id}?scope=all' },
    { orderNo: 2, name: '任务-反向-缺少认证头', method: 'GET', urlTemplate: '/task/{id}?scope=all' },
    { orderNo: 3, name: '任务-边界外-路径', method: 'GET', urlTemplate: '/task/0?scope=all' },
    { orderNo: 4, name: '任务-边界内-路径', method: 'GET', urlTemplate: '/task/1?scope=deep' },
    { orderNo: 5, name: '任务-正向-另一个查询参数', method: 'GET', urlTemplate: '/task/{id}?scope=deep' },
    { orderNo: 6, name: '任务-正向-应用', method: 'POST', urlTemplate: '/task/{id}?scope=all' },
    { orderNo: 7, name: '历史用例' },
    { orderNo: 8, name: '另一个历史用例' },
  ]
  const data = normalizeApiConfigCases(stringify({ cases: rows }), true)!
  const orders = (groups: ReturnType<typeof groupApiCandidateCases>) => groups.map((group) => group.cases.map((row) => row.orderNo))
  expect(orders(groupApiCandidateCases(data.cases))).toEqual([[1, 2], [3], [4], [5], [6], [7], [8]])
  const sources = { coverageGaps: [], cases: rows.slice(0, 4).map((row) => ({
    caseOrderNo: row.orderNo, name: row.orderNo === 4 ? '不属于当前产物' : row.name,
    interfaceId: 'if-1', recordVersion: 3, actionIds: [],
  })) }
  expect(orders(groupApiCandidateCases(data.cases, sources))).toEqual([[1, 2, 3], [4], [5], [6], [7], [8]])
  const duplicate = { ...sources, cases: [...sources.cases, sources.cases[2]] }
  expect(orders(groupApiCandidateCases(data.cases, duplicate))).toEqual([[1, 2], [3], [4], [5], [6], [7], [8]])
  expect(apiCaseScenario(rows[2].name)).toBe('边界')
  expect(apiCaseScenario(rows[7].name)).toBe('未分类')
})

it('从历史键表准确序列化源用例，保留未知字段、空值和长模板', () => {
  const raw = {
    oldCase: { title: '旧式命名', httpMethod: 'get', endpoint: '/legacy/' + '{{taskId}}'.repeat(30),
      sort: 2, compatibility: { neg: false, zero: 0, missing: null, empty: '', mixed: [null, { data: 'a\nb' }] } },
    firstCase: { title: '前一条', path: '/other', sort: 1 },
  }
  const data = normalizeApiConfigCases(stringify(raw), true)!
  expect(data.cases.map((row) => row.name)).toEqual(['前一条', '旧式命名'])
  expect(parse(apiCandidateCaseYaml(data.cases[1]))).toEqual({ cases: [raw.oldCase] })
  expect(normalizeApiConfigCases('cases: { unknown: { title: helper } }', true)).toBeNull()
  expect(normalizeApiConfigCases('cases: [{name: ok}, malformed]', true)).toBeNull()
})
