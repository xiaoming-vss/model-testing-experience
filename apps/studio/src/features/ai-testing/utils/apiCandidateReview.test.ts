import { expect, it } from 'vitest'
import { parse, stringify } from 'yaml'
import { apiCandidateCaseYaml, apiCandidateYamlHash, apiCaseScenario, groupApiCandidateCases } from './apiCandidateReview'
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
  expect(parse(apiCandidateCaseYaml(data.cases[1])!)).toEqual({ cases: [raw.oldCase] })
  expect(normalizeApiConfigCases('cases: { unknown: { title: helper } }', true)).toBeNull()
  expect(normalizeApiConfigCases('cases: [{name: ok}, malformed]', true)).toBeNull()
})

it('完整保留选中节点的标量拼写、块缩进及内部锚点', () => {
  const content = `cases:
  - name: 重复
    orderNo: 2
    bodyJson:
      state: 'on'
      yesValue: "yes"
      date: '2026-01-02'
      counter: 9007199254740993
      docs: &local |2+
        第一行

      repeated: *local
  - name: 重复
    orderNo: 1
    bodyJson: {state: "off", nil: null, flag: false, empty: ""}
`
  const { cases } = normalizeApiConfigCases(content, true)!
  expect(apiCandidateCaseYaml(cases[1])).toBe('cases:\n' + content.slice(content.indexOf('  - name'), content.indexOf('  - name', 12)))
  expect(apiCandidateCaseYaml(cases[0])).toContain('state: "off", nil: null, flag: false, empty: ""')
  expect(parse(apiCandidateCaseYaml(cases[1])!).cases[0].bodyJson.repeated).toBe('第一行\n\n')
})

it.each([
  'shared: &outer { flag: false }\ncases: [{ name: use, bodyJson: *outer }]',
  '%YAML 1.1\n---\ncases: [{ name: use, bodyJson: { saved: yes } }]',
  '%TAG !local! tag:yaml.org,2002:\n---\ncases: [{ name: use, bodyJson: { saved: !local!str on } }]',
])('需继承文档上下文时保留整份原文', (body) => {
  const data = normalizeApiConfigCases(body, true)!
  expect(apiCandidateCaseYaml(data.cases[0])).toBeNull()
  expect(data.originalContent).toBe(body)
})

it('递归锚点进入既有整份原文路径，避免展开循环字段', () => {
  const body = 'cases:\n- name: 循环\n  bodyJson: &body { nested: *body }\n'
  expect(normalizeApiConfigCases(body, true)).toBeNull()
})

it('仅归组可识别相对路径、HTTP URL 和带基址模板的路径', () => {
  const paths = ['n/a', 'n/a', 'unknown', '/literal/0?q=1', '/literal/0?q=1',
    'https://example.test/route/{id}', '{{baseUrl}}/tasks/{id}?scope=query', '//ambiguous']
  const data = normalizeApiConfigCases(stringify({ cases: paths.map((path, index) => ({
    orderNo: index + 1, name: '用例', method: 'GET', path,
  })) }), true)!
  expect(groupApiCandidateCases(data.cases).map((group) => [group.linked, group.cases.length]))
    .toEqual([[false, 1], [false, 1], [false, 1], [true, 2], [true, 1], [true, 1], [false, 1]])
  const sources = { cases: [1, 2].map(caseOrderNo => ({ caseOrderNo, interfaceId: 'placeholder', recordVersion: 1, actionIds: [] })), coverageGaps: [] }
  expect(groupApiCandidateCases(data.cases, sources).slice(0, 2).map((group) => [group.linked, group.cases.length]))
    .toEqual([[false, 1], [false, 1]])
})

it('YAML 摘要使用控制面的 UTF-8 和行结束符约定', async () => {
  const expected = 'sha256:8bc57234e533a18db1cfe876228df3b37efb583843554f627ea338a45833c420'
  await expect(apiCandidateYamlHash('cases:\r\n- name: 登录\r\n')).resolves.toBe(expected)
  await expect(apiCandidateYamlHash('cases:\r- name: 登录\n')).resolves.toBe(expected)
  await expect(apiCandidateYamlHash('cases:\n- name: 登录')).resolves.not.toBe(expected)
})
