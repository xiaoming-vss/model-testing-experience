import type { RepositoryProfileRepository, RepositoryProfileRole } from '../types'

export type RepositoryRoleTone = 'blue' | 'green' | 'purple' | 'amber' | 'indigo' | 'slate'

const roleMeta: Record<RepositoryProfileRole, { label: string; color: string; tone: RepositoryRoleTone }> = {
  frontend: { label: '前端', color: 'blue', tone: 'blue' },
  backend: { label: '后端', color: 'green', tone: 'green' },
  fullstack: { label: '全栈', color: 'purple', tone: 'purple' },
  infra: { label: '基础设施', color: 'orange', tone: 'amber' },
  test: { label: '测试', color: 'cyan', tone: 'indigo' },
  unknown: { label: '未知', color: 'default', tone: 'slate' },
}

export function repositoryRoleMeta(role: string) {
  return roleMeta[role as RepositoryProfileRole] ?? { label: role || '未知', color: 'default', tone: 'slate' as const }
}

export function formatProfileConfidence(value: number | null) {
  if (value === null || !Number.isFinite(value)) return '-'
  return `${Math.round(value * 100)}%`
}

/** 画像摘要里的角色分布，例如「前端 2 · 后端 1」；完全无法识别时返回「未识别」。 */
export function summarizeProfileRoles(repositories: RepositoryProfileRepository[]) {
  const counts = new Map<RepositoryProfileRole, number>()
  for (const repository of repositories) {
    if (!repository.role || repository.role === 'unknown') continue
    counts.set(repository.role, (counts.get(repository.role) ?? 0) + 1)
  }
  if (!counts.size) return '未识别'
  return Array.from(counts, ([role, count]) => `${repositoryRoleMeta(role).label} ${count}`).join(' · ')
}

/** 已识别仓库的平均置信度；未知角色不计入，避免读取失败的仓库拉低整体判断。 */
export function averageProfileConfidence(repositories: RepositoryProfileRepository[]) {
  const values = repositories
    .filter(repository => repository.role !== 'unknown' && Number.isFinite(repository.confidence))
    .map(repository => repository.confidence)
  if (!values.length) return null
  return values.reduce((sum, value) => sum + value, 0) / values.length
}

/** 置信度环使用的 0–1 比例；非法值按 0 处理。 */
export function profileConfidenceRatio(value: number) {
  return Number.isFinite(value) ? Math.min(Math.max(value, 0), 1) : 0
}
