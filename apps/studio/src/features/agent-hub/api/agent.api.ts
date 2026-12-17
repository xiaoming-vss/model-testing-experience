import { request } from '@/shared/api/request'

export const labels = {
  'sprint:create': '创建迭代',
  'requirement:create': '创建需求',
  'project:read': '项目',
  'sprint:read': '迭代',
  'requirement:read': '需求正文',
  'case:read': '功能用例',
  'generation:read': '生成图谱与候选摘要',
  'candidate:read': '候选正文与来源',
  'generation:run': '发起平台生成',
  'generation:cancel': '取消本授权发起的生成',
  'generation:external': '外部生成功能链候选',
  'generation:self-check': '记录功能候选自检与答复',
}
export type Operation = keyof typeof labels
export type Pair = { projectId: string; operation: Operation }
export type Device = { clientName: string; operations: Operation[]; requestId: string; expiresAt: string }
export type Grant = {
  grantId: string
  name: string
  kind: string
  pairs: (Pair & { effective: boolean })[]
  active: boolean
  expiresAt: string
  revokedAt: string | null
  lastUsedAt: string | null
}
export type AuditEvent = { eventId: string; grantId?: string; operation: string; outcome: number; createdAt: string }
type Page<T> = { items: T[]; hasMore: boolean }
const root = '/v1/agent-hub'
function post<T>(path: string, body?: object) {
  return request<T>(root + path, { method: 'POST', body: JSON.stringify(body) })
}
export const agentApi = {
  grants: (page: number) => request<Page<Grant> & { enabled: boolean; supportedOperations?: Operation[] }>(root + '/grants?page=' + page, {}, { normalizeListResponse: false }),
  audit: (page: number) => request<Page<AuditEvent>>(root + '/audit?page=' + page, {}, { normalizeListResponse: false }),
  inspect: (userCode: string) => post<Device>('/device/inspect', { userCode }),
  decide: (requestId: string, pairs?: Pair[]) => post('/device/decision', pairs
    ? { requestId, decision: 'approve', pairs, expiresAt: new Date(Date.now() + 86400000).toISOString() }
    : { requestId, decision: 'deny' }),
  create: (name: string, pairs: Pair[], days: number) => post<{ pat: string }>('/pats', {
    name, pairs, expiresAt: new Date(Date.now() + days * 86400000).toISOString(),
  }),
  revoke: (id: string) => post('/grants/' + encodeURIComponent(id) + '/revoke'),
}
