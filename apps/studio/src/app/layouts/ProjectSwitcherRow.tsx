import {
  CheckOutlined,
  SettingOutlined,
  StarFilled,
  StarOutlined,
  UserOutlined,
} from '@ant-design/icons'
import { Tooltip } from 'antd'
import { roleLabels } from '@/domain/projects/hooks/projectPermissions'
import type { Project, ProjectRole } from '@/domain/projects/types'
import { cx } from '@/shared/utils/cx'

const AVATAR_BG_TOKENS = [
  'var(--app-accent)',
  'var(--chart-success)',
  'var(--app-menu-accent)',
  'var(--chart-pending)',
  'var(--chart-positive)',
  'var(--app-status-review-text)',
] as const

const ROLE_BADGE_CLASSES: Record<ProjectRole, string> = {
  owner: 'border-[var(--app-accent-border)] bg-[var(--app-accent-surface)] text-[var(--app-accent)]',
  member: 'border-[var(--app-status-completed-border)] bg-[var(--app-status-completed-bg)] text-[var(--app-status-completed-text)]',
  viewer: 'border-[var(--app-status-neutral-border)] bg-[var(--app-status-neutral-bg)] text-[var(--app-status-neutral-text)]',
  developer: 'border-[var(--app-status-warning-border)] bg-[var(--app-status-warning-bg)] text-[var(--app-status-warning-text)]',
}

const COMPACT_ROLE_LABELS: Record<ProjectRole, string> = {
  owner: '所有者',
  member: '成员',
  viewer: '只读',
  developer: '仅Bug',
}

function projectMonogram(name: string) {
  const trimmed = name.trim()
  if (!trimmed) return 'P'
  const words = trimmed.split(/[\s_-]+/).filter(Boolean)
  if (words.length >= 2 && /^[A-Za-z0-9]/.test(words[0]) && /^[A-Za-z0-9]/.test(words[1])) {
    return `${words[0][0]}${words[1][0]}`.toUpperCase()
  }
  return trimmed.slice(0, /^[A-Za-z0-9]/.test(trimmed) ? 2 : 1).toUpperCase()
}

function projectAvatarToken(id: string) {
  let hash = 0
  for (let i = 0; i < id.length; i += 1) {
    hash = (hash * 31 + id.charCodeAt(i)) >>> 0
  }
  return AVATAR_BG_TOKENS[hash % AVATAR_BG_TOKENS.length]
}

export function ProjectAvatar({ id, name, size }: { id: string; name: string; size: 'sm' | 'md' }) {
  const dimension = size === 'sm' ? 'h-5 w-5 rounded-[5px] text-[10px]' : 'h-[26px] w-[26px] rounded-md text-[11px]'
  return (
    <span
      aria-hidden="true"
      className={cx('inline-flex shrink-0 items-center justify-center font-semibold text-[var(--app-reading-on-accent)] select-none', dimension)}
      style={{ backgroundColor: projectAvatarToken(id) }}
    >
      {projectMonogram(name)}
    </span>
  )
}

export function ProjectRoleBadge({ role }: { role?: ProjectRole }) {
  if (!role) return null
  return (
    <span
      className={cx(
        'inline-flex shrink-0 items-center rounded-full border px-1.5 py-0.5 text-[11px] font-medium leading-none whitespace-nowrap',
        ROLE_BADGE_CLASSES[role],
      )}
      title={roleLabels[role]}
    >
      {COMPACT_ROLE_LABELS[role]}
    </span>
  )
}

type ProjectSwitcherRowProps = {
  project: Project
  projectId: string
  isActive: boolean
  isPinned: boolean
  canRead: boolean
  canManage: boolean
  bugOnly: boolean
  onSelect: () => void
  onTogglePin: () => void
  onOpenMembers: () => void
  onOpenSettings: () => void
}

export function ProjectSwitcherRow({
  project,
  projectId,
  isActive,
  isPinned,
  canRead,
  canManage,
  bugOnly,
  onSelect,
  onTogglePin,
  onOpenMembers,
  onOpenSettings,
}: ProjectSwitcherRowProps) {
  return (
    <div
      role="option"
      aria-selected={isActive}
      className={cx(
        'group flex items-center gap-2.5 rounded-lg px-2.5 py-2 transition-colors',
        isActive ? 'bg-[var(--app-accent-surface)]' : 'hover:bg-[var(--button-quiet-hover-bg)]',
      )}
    >
      <button
        type="button"
        className="flex min-w-0 flex-1 cursor-pointer items-center gap-2.5 border-0 bg-transparent p-0 text-left"
        onClick={onSelect}
      >
        <ProjectAvatar id={projectId} name={project.name} size="md" />
        <div className="min-w-0 flex-1">
          <div className="project-switcher-row-title flex min-w-0 items-center gap-1.5">
            <span className="truncate text-[13px] font-semibold text-[var(--app-shell-text)]">{project.name}</span>
            <ProjectRoleBadge role={project.role} />
          </div>
          <div className="mt-0.5 truncate text-[11px] text-[var(--app-shell-text-muted)]">
            {project.description?.trim() || '暂无项目描述'}
          </div>
        </div>
      </button>

      <div className="flex shrink-0 items-center gap-0.5 opacity-0 transition-opacity group-hover:opacity-100 group-focus-within:opacity-100">
        <Tooltip title={isPinned ? '取消置顶' : '置顶常用'}>
          <button
            type="button"
            aria-label={isPinned ? `取消置顶 ${project.name}` : `置顶 ${project.name}`}
            className={cx(
              'inline-flex h-6 w-6 cursor-pointer items-center justify-center rounded border-0 bg-transparent text-xs transition-colors hover:bg-[var(--button-hover-bg)]',
              isPinned ? 'text-[var(--chart-pending)]' : 'text-[var(--app-shell-text-muted)]',
            )}
            onClick={(event) => { event.stopPropagation(); onTogglePin() }}
          >
            {isPinned ? <StarFilled aria-hidden="true" /> : <StarOutlined aria-hidden="true" />}
          </button>
        </Tooltip>
        {canRead && !bugOnly ? (
          <>
            <Tooltip title="项目成员">
              <button
                type="button"
                aria-label={`${project.name} 项目成员`}
                className="inline-flex h-6 w-6 cursor-pointer items-center justify-center rounded border-0 bg-transparent text-xs text-[var(--app-shell-text-muted)] transition-colors hover:bg-[var(--button-hover-bg)] hover:text-[var(--app-shell-text)]"
                onClick={(event) => { event.stopPropagation(); onOpenMembers() }}
              >
                <UserOutlined aria-hidden="true" />
              </button>
            </Tooltip>
            <Tooltip title={canManage ? '项目设置' : '仅项目所有者可以操作'}>
              <button
                type="button"
                aria-label={`${project.name} 项目设置`}
                disabled={!canManage}
                className={cx(
                  'inline-flex h-6 w-6 items-center justify-center rounded border-0 bg-transparent text-xs transition-colors',
                  canManage
                    ? 'cursor-pointer text-[var(--app-shell-text-muted)] hover:bg-[var(--button-hover-bg)] hover:text-[var(--app-shell-text)]'
                    : 'cursor-not-allowed text-[var(--app-shell-text-muted)] opacity-40',
                )}
                onClick={(event) => { event.stopPropagation(); if (canManage) onOpenSettings() }}
              >
                <SettingOutlined aria-hidden="true" />
              </button>
            </Tooltip>
          </>
        ) : null}
      </div>

      {isActive ? <CheckOutlined className="shrink-0 text-xs text-[var(--app-accent)]" aria-hidden="true" /> : null}
    </div>
  )
}
