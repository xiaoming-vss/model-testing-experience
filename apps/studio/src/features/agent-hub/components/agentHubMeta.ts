import { labels, type Grant, type Operation } from '../api/agent.api'

export type AgentHubSection = 'grants' | 'device' | 'pat' | 'audit' | 'install' | 'usage'

type OperationGroupKey = 'basic' | 'gen_read' | 'platform_ai' | 'external_ai' | 'creation'

export type OperationGroup = {
  key: OperationGroupKey
  label: string
  risk: boolean
  operations: readonly Operation[]
}

export const INITIAL_OPERATIONS: Operation[] = ['project:read', 'sprint:read', 'requirement:read', 'case:read']

export const OPERATION_GROUPS: readonly OperationGroup[] = [
  {
    key: 'basic',
    label: '基础读取',
    risk: false,
    operations: ['project:read', 'sprint:read', 'requirement:read', 'case:read'],
  },
  {
    key: 'creation',
    label: '项目创建操作',
    risk: true,
    operations: ['sprint:create', 'requirement:create'],
  },
  {
    key: 'gen_read',
    label: '生成查看',
    risk: false,
    operations: ['generation:read', 'candidate:read'],
  },
  {
    key: 'platform_ai',
    label: '平台生成',
    risk: true,
    operations: ['generation:run', 'generation:cancel'],
  },
  {
    key: 'external_ai',
    label: '外部协作',
    risk: true,
    operations: ['generation:external', 'generation:self-check'],
  },
]

export const PERMISSION_PRESETS: readonly { id: string; label: string; operations: readonly Operation[] }[] = [
  {
    id: 'readonly',
    label: '只读助手',
    operations: ['project:read', 'sprint:read', 'requirement:read', 'case:read'],
  },
  {
    id: 'external',
    label: '外部协作',
    operations: ['project:read', 'sprint:read', 'requirement:read', 'case:read', 'generation:read', 'candidate:read', 'generation:external', 'generation:self-check'],
  },
  {
    id: 'platform',
    label: '平台 AI',
    operations: ['project:read', 'sprint:read', 'requirement:read', 'generation:read', 'candidate:read', 'generation:run', 'generation:cancel'],
  },
]

const GROUP_BY_OP: Partial<Record<Operation, OperationGroup>> = Object.fromEntries(
  OPERATION_GROUPS.flatMap(group => group.operations.map(op => [op, group])),
)

export function requiredPermission(op: Operation): 'execute' | 'project_read' | 'read' | 'write' {
  if (op === 'sprint:create' || op === 'requirement:create') return 'write'
  if (op === 'generation:run' || op === 'generation:cancel' || op === 'generation:external' || op === 'generation:self-check') {
    return 'execute'
  }
  return op === 'project:read' ? 'project_read' : 'read'
}

export function isRiskOperation(op: Operation): boolean {
  return Boolean(GROUP_BY_OP[op]?.risk)
}

export function formatAgentTime(value: string): string {
  return new Date(value).toLocaleString()
}

export function grantKindLabel(kind: string): string {
  if (kind === 'pat') return 'PAT 令牌'
  if (kind === 'device') return 'CLI 设备授权'
  return kind
}

export function grantStatusMeta(grant: Grant): { label: string; tone: 'tone-green' | 'tone-slate' } {
  if (grant.active) return { label: '有效', tone: 'tone-green' }
  return { label: grant.revokedAt ? '已撤销' : '已失效', tone: 'tone-slate' }
}

type GroupedGrantProject = {
  projectId: string
  projectName: string
  items: Grant['pairs']
  categoryLabels: string[]
  hasRisk: boolean
}

export function groupGrantPairs(
  pairs: Grant['pairs'],
  resolveProjectName: (projectId: string) => string,
): GroupedGrantProject[] {
  const byProject = new Map<string, Grant['pairs']>()
  for (const pair of pairs) {
    const existing = byProject.get(pair.projectId)
    if (existing) existing.push(pair)
    else byProject.set(pair.projectId, [pair])
  }
  return Array.from(byProject.entries()).map(([projectId, items]) => {
    const seenGroups = new Set<OperationGroupKey>()
    let hasRisk = false
    for (const item of items) {
      const group = GROUP_BY_OP[item.operation]
      if (group) {
        seenGroups.add(group.key)
        if (group.risk) hasRisk = true
      }
    }
    const categoryLabels = OPERATION_GROUPS
      .filter(group => seenGroups.has(group.key))
      .map(group => group.label)
    return {
      projectId,
      projectName: resolveProjectName(projectId),
      items,
      categoryLabels,
      hasRisk,
    }
  })
}

export function operationLabel(op: string): string {
  return Object.hasOwn(labels, op) ? labels[op as Operation] : op
}
