import { sha256Hex } from '@/shared/utils/crypto'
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

export function rebindApiCandidateCase(
  previous: ApiConfigCaseView[], next: ApiConfigCaseView[], selected: ApiConfigCaseView,
): ApiConfigCaseView | null | undefined {
  if (selected.reviewSourceKey !== undefined) {
    return next.find((row) => row.reviewSourceKey === selected.reviewSourceKey)
  }

  // Only the lossless snippet can distinguish rows sharing the same display identity.
  if (selected.yaml && previous.filter((row) => row.yaml === selected.yaml).length === 1) {
    const exact = next.filter((row) => row.yaml === selected.yaml)
    if (exact.length === 1) return exact[0]
  }

  const possible = next.filter((row) => row.reviewIdentity === selected.reviewIdentity)
  if (!possible.length) return undefined
  // An explicit ordinal corroborates an otherwise unique named route, but never breaks a tie.
  const order = selected.orderNo
  if (possible.length === 1 && order && Number.isSafeInteger(order) && order > 0 && possible[0].orderNo === order &&
    previous.filter((row) => row.reviewIdentity === selected.reviewIdentity).length === 1 &&
    previous.filter((row) => row.orderNo === order).length === 1 && next.filter((row) => row.orderNo === order).length === 1) {
    return possible[0]
  }
  return null
}

export async function apiCandidateYamlHash(content: string) {
  const normalized = content.replace(/\r\n?/g, '\n')
  return `sha256:${await sha256Hex(new TextEncoder().encode(`yaml\0${normalized}`).buffer)}`
}

function isRecognizableRoute(path: string) {
  return /^\/(?!\/)/.test(path) ||
    /^https?:\/\/[^/\s?#]+(?:[/?#]|$)/.test(path) ||
    /^\{\{\s*[A-Za-z_][\w.-]*\s*\}\}\//.test(path)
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
    const hasRoute = /^(GET|POST|PUT|DELETE|PATCH|HEAD|OPTIONS|TRACE|CONNECT)$/.test(method) && isRecognizableRoute(path) &&
      ['path', 'urlTemplate', 'url', 'endpoint'].some((field) => {
        const value = apiCase.source[field]
        return typeof value === 'string' && value.trim() === path
      })
    const key = hasRoute && identity ? JSON.stringify(['source', identity.interfaceId, identity.recordVersion, method])
      : hasRoute ? JSON.stringify(['route', method, path]) : apiCase.key
    const existing = groups.get(key)
    if (existing) existing.cases.push(apiCase)
    else groups.set(key, { key, method, path, linked: hasRoute, cases: [apiCase] })
  }
  return [...groups.values()]
}

export function apiCandidateCaseYaml(apiCase: ApiConfigCaseView) {
  return apiCase.yaml ?? null
}
