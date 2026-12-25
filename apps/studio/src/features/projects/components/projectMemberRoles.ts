import type { ProjectRole } from '@/domain/projects/types'

export type MemberRoleFilter = 'all' | ProjectRole
export type AssignableProjectRole = Exclude<ProjectRole, 'owner'>

export interface ProjectRoleMeta {
  value: ProjectRole
  label: string
  short: string
  toneClass: string
  desc: string
  caps: readonly [string, boolean][]
}

export const PROJECT_ROLE_META: Record<ProjectRole, ProjectRoleMeta> = {
  owner: {
    value: 'owner',
    label: '所有者',
    short: '所有者',
    toneClass: 'tone-amber',
    desc: '项目最高管理权：成员管理、项目设置、仓库绑定与所有权转移',
    caps: [
      ['需求、迭代与资产读写', true],
      ['执行测试与管理缺陷', true],
      ['项目设置与仓库绑定', true],
      ['添加/移除成员与转移所有权', true],
    ],
  },
  member: {
    value: 'member',
    label: '普通成员',
    short: '普通成员',
    toneClass: 'tone-blue',
    desc: '可读写需求、迭代、用例、测试执行与 Bug，不可修改项目设置',
    caps: [
      ['需求、迭代与资产读写', true],
      ['执行测试与管理缺陷', true],
      ['项目设置与仓库绑定', false],
      ['添加/移除成员与转移所有权', false],
    ],
  },
  viewer: {
    value: 'viewer',
    label: '只读成员',
    short: '只读成员',
    toneClass: 'tone-slate',
    desc: '仅浏览需求、测试资产、执行报告与 Bug，不可执行写操作',
    caps: [
      ['查看需求、迭代与测试报告', true],
      ['编辑用例或发起测试执行', false],
      ['项目设置与仓库绑定', false],
      ['添加/移除成员与转移所有权', false],
    ],
  },
  developer: {
    value: 'developer',
    label: '开发（仅 Bug）',
    short: '开发',
    toneClass: 'tone-purple',
    desc: '仅进入 Bug 列表，支持评论、转派与状态流转，不可访问其他模块',
    caps: [
      ['查看 Bug 列表与详情', true],
      ['评论、转派与流转 Bug 状态', true],
      ['访问需求、测试单与资产库', false],
      ['项目设置与成员管理', false],
    ],
  },
}

export const ASSIGNABLE_ROLE_OPTIONS: { value: AssignableProjectRole; label: string; desc: string }[] = (
  ['member', 'viewer', 'developer'] as const
).map(role => ({
  value: role,
  label: PROJECT_ROLE_META[role].label,
  desc: PROJECT_ROLE_META[role].desc,
}))

export const ROLE_FILTER_ITEMS: { key: MemberRoleFilter; label: string }[] = [
  { key: 'all', label: '全部成员' },
  { key: 'owner', label: '所有者' },
  { key: 'member', label: '普通成员' },
  { key: 'viewer', label: '只读成员' },
  { key: 'developer', label: '开发（仅 Bug）' },
]

const AVATAR_TONES = ['tone-blue', 'tone-indigo', 'tone-purple', 'tone-green', 'tone-amber'] as const

export function memberAvatarTone(name: string): string {
  let hash = 0
  for (let i = 0; i < name.length; i += 1) {
    hash = (hash * 31 + name.charCodeAt(i)) >>> 0
  }
  return AVATAR_TONES[hash % AVATAR_TONES.length]
}

export function memberInitials(name: string): string {
  const trimmed = name.trim()
  if (!trimmed) return '?'
  return /[\u4e00-\u9fff]/.test(trimmed[0]) ? trimmed.slice(0, 1) : trimmed.slice(0, 2).toUpperCase()
}
