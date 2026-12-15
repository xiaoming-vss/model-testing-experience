import { request } from '@/shared/api/request'

export const domains = { ai: 'AI 生成', api: 'API 执行', ui: 'UI 执行', perf: '性能测试', integration: '外部集成' }
export type Domain = keyof typeof domains
export type NodeRule = { domain: Domain; workerId: string; labels: string[]; draining: boolean }
export type WorkerNode = NodeRule & { online: boolean; lastSeenAt: string; active: number; capabilities: string[] }
export type Policy = { domain: Domain; projectId: string; requiredLabel: string; maxActive: number }
export type Runtime = {
  projects: Record<string, string>
  queues: { domain: Domain; pending: number; active: number; unknown: number; oldestSeconds: number }[]
  nodes: WorkerNode[]
  policies: Policy[]
  tasks: { domain: Domain; taskId: string; taskType: string; status: string; workerId: string; projectId: string | null; createdAt: string; traceId: string | null }[]
}

export const runtimeApi = {
  database: () => request<DatabaseHealth>('/v1/admin/runtime/database'),
  overview: () => request<Runtime>('/v1/admin/runtime'),
  node: (body: NodeRule) => request('/v1/admin/runtime/nodes', { method: 'PUT', body: JSON.stringify(body) }),
  policy: (body: Policy) => request('/v1/admin/runtime/policies', { method: 'PUT', body: JSON.stringify(body) }),
}

export type DatabaseHealth = {
  total: number; errors: number; slow: number; samples: number; p95: number; p99: number
  size: number | null; checkedout: number | null; overflow: number | null
  locks: Record<string, number>
  tables: { name: string; rows: number; bytes: number }[]
}
