import { stringify } from 'yaml'
import type { ApiMatchCaseSource, ApiMatchOutputSources } from '../api/apiInterfaceMatch.api'
import type { ApiConfigCaseView } from './apiConfigDiagram'

export const apiCaseScenarios = ['正向', '反向', '边界', '未分类'] as const
export type ApiCaseScenario = typeof apiCaseScenarios[number]

export function apiCaseScenario(name: string): ApiCaseScenario {
  const token = /(?:^|[-－—])\s*(正向|反向|边界(?:内|外)?|越界)\s*(?:[-－—]|$)/.exec(name)?.[1]
  if (token === '正向' || token === '反向') return token
  return token ? '边界' : '未分类'
}

export type ApiCandidateGroup = {
  key: string
  method: string
  path: string
  linked: boolean
  cases: ApiConfigCaseView[]
}

export function groupApiCandidateCases(cases: ApiConfigCaseView[], sources?: ApiMatchOutputSources): ApiCandidateGroup[] {
  const caseCounts = new Map<unknown, number>()
  for (const { source: { orderNo } } of cases) caseCounts.set(orderNo, (caseCounts.get(orderNo) ?? 0) + 1)
  const sourcesByOrder = new Map<number, ApiMatchCaseSource | null>()
  for (const source of sources?.cases ?? []) {
    sourcesByOrder.set(source.caseOrderNo, sourcesByOrder.has(source.caseOrderNo) ? null : source)
  }
  const groups = new Map<string, ApiCandidateGroup>()

  for (const apiCase of cases) {
    const order = apiCase.source.orderNo
    const source = typeof order === 'number' && Number.isSafeInteger(order) && order > 0 &&
      caseCounts.get(order) === 1 ? sourcesByOrder.get(order) : undefined
    const identity = source?.interfaceId && Number.isSafeInteger(source.recordVersion) &&
      (source.name === undefined || source.name === apiCase.name) ? source : undefined
    const { method, path } = apiCase
    const hasRoute = /^(GET|POST|PUT|DELETE|PATCH|HEAD|OPTIONS|TRACE|CONNECT)$/.test(method) && path !== '-' &&
      ['path', 'urlTemplate', 'url', 'endpoint'].some((field) => {
        const value = apiCase.source[field]
        return typeof value === 'string' && value.trim() === path
      })
    const key = identity ? JSON.stringify(['source', identity.interfaceId, identity.recordVersion, method])
      : hasRoute ? JSON.stringify(['route', method, path]) : apiCase.key
    const existing = groups.get(key)
    if (existing) existing.cases.push(apiCase)
    else groups.set(key, { key: apiCase.key, method, path, linked: Boolean(identity || hasRoute), cases: [apiCase] })
  }
  return [...groups.values()]
}

export function apiCandidateCaseYaml(apiCase: ApiConfigCaseView) {
  return stringify({ cases: [apiCase.source] }, { lineWidth: 0 })
}
