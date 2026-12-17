import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import {
  DownOutlined,
  PlusOutlined,
  SearchOutlined,
  SettingOutlined,
  UserOutlined,
} from '@ant-design/icons'
import { Input, Popover, Spin, Tooltip, type InputRef } from 'antd'
import { hasProjectPermission, isBugOnlyProject } from '@/domain/projects/hooks/projectPermissions'
import type { Project } from '@/domain/projects/types'
import { cx } from '@/shared/utils/cx'
import { normalizeProjectId } from '@/utils/format'
import { ProjectAvatar, ProjectRoleBadge, ProjectSwitcherRow } from './ProjectSwitcherRow'

const PINNED_STORAGE_KEY = 'mtx-pinned-projects'

function readPinnedIds(): string[] {
  try {
    const raw = window.localStorage.getItem(PINNED_STORAGE_KEY)
    if (!raw) return []
    const parsed = JSON.parse(raw)
    return Array.isArray(parsed) ? parsed.filter((item): item is string => typeof item === 'string') : []
  } catch {
    return []
  }
}

function writePinnedIds(ids: string[]) {
  try {
    window.localStorage.setItem(PINNED_STORAGE_KEY, JSON.stringify(ids))
  } catch {
    // 忽略受限环境下的 localStorage 写入失败
  }
}

function useProjectSwitcherShortcut(onToggle: () => void) {
  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent) {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        const target = event.target as HTMLElement | null
        if (target && (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.isContentEditable)) return
        event.preventDefault()
        onToggle()
      }
    }
    document.addEventListener('keydown', handleKeyDown)
    return () => document.removeEventListener('keydown', handleKeyDown)
  }, [onToggle])
}

type SwitcherFooterProps = {
  currentId: string
  canReadActive: boolean
  canManageActive: boolean
  bugOnly: boolean
  onCreate: () => void
  onOpenMembers: () => void
  onOpenSettings: () => void
}

function ProjectSwitcherFooter({
  currentId,
  canReadActive,
  canManageActive,
  bugOnly,
  onCreate,
  onOpenMembers,
  onOpenSettings,
}: SwitcherFooterProps) {
  if (bugOnly) return null
  return (
    <div className="flex items-center gap-1.5 border-t border-[var(--app-glass-divider)] bg-[var(--app-surface-raised)] p-2">
      <button
        type="button"
        className="inline-flex h-8 flex-1 cursor-pointer items-center justify-center gap-1.5 rounded-lg border border-[var(--app-accent-border)] bg-[var(--app-accent-surface)] px-3 text-xs font-semibold text-[var(--app-accent)] transition-colors hover:border-[var(--app-accent)]"
        onClick={onCreate}
      >
        <PlusOutlined aria-hidden="true" />
        <span>新建项目</span>
      </button>
      {currentId && canReadActive ? (
        <>
          <button
            type="button"
            className="inline-flex h-8 shrink-0 cursor-pointer items-center gap-1 rounded-lg border border-[var(--button-border)] bg-[var(--button-bg)] px-2.5 text-xs font-medium text-[var(--button-text)] transition-colors hover:border-[var(--button-hover-border)] hover:bg-[var(--button-hover-bg)]"
            onClick={onOpenMembers}
          >
            <UserOutlined aria-hidden="true" />
            <span>项目成员</span>
          </button>
          <Tooltip title={canManageActive ? undefined : '仅项目所有者可以操作'}>
            <button
              type="button"
              disabled={!canManageActive}
              className={cx(
                'inline-flex h-8 shrink-0 items-center gap-1 rounded-lg border border-[var(--button-border)] bg-[var(--button-bg)] px-2.5 text-xs font-medium text-[var(--button-text)] transition-colors',
                canManageActive
                  ? 'cursor-pointer hover:border-[var(--button-hover-border)] hover:bg-[var(--button-hover-bg)]'
                  : 'cursor-not-allowed opacity-45',
              )}
              onClick={() => { if (canManageActive) onOpenSettings() }}
            >
              <SettingOutlined aria-hidden="true" />
              <span>项目设置</span>
            </button>
          </Tooltip>
        </>
      ) : null}
    </div>
  )
}

type SwitcherListProps = {
  loading: boolean
  query: string
  pinnedProjects: Project[]
  otherProjects: Project[]
  renderRow: (project: Project) => ReactNode
}

function ProjectSwitcherList({ loading, query, pinnedProjects, otherProjects, renderRow }: SwitcherListProps) {
  return (
    <div className="max-h-[300px] space-y-2 overflow-y-auto p-2" role="listbox" aria-label="项目列表">
      {loading ? <div className="grid place-items-center py-6"><Spin size="small" /></div> : null}
      {!loading && pinnedProjects.length > 0 ? (
        <div className="space-y-0.5">
          <div className="px-2 pb-1 text-[11px] font-medium text-[var(--app-shell-text-muted)]">置顶常用 ({pinnedProjects.length})</div>
          {pinnedProjects.map(renderRow)}
        </div>
      ) : null}
      {!loading && otherProjects.length > 0 ? (
        <div className="space-y-0.5">
          <div className="px-2 pb-1 text-[11px] font-medium text-[var(--app-shell-text-muted)]">
            {pinnedProjects.length > 0 ? '其它项目' : '全部项目'} ({otherProjects.length})
          </div>
          {otherProjects.map(renderRow)}
        </div>
      ) : null}
      {!loading && pinnedProjects.length === 0 && otherProjects.length === 0 ? (
        <div className="py-6 text-center text-xs text-[var(--app-shell-text-muted)]">{query.trim() ? '未找到匹配项目' : '暂无项目'}</div>
      ) : null}
    </div>
  )
}

type ProjectSwitcherProps = {
  projects: Project[]
  activeProjectId?: string
  activeProject?: Project
  loading?: boolean
  canReadActive: boolean
  canManageActive: boolean
  bugOnly: boolean
  onSelectProject: (projectId: string) => void
  onOpenMembers: (projectId: string) => void
  onOpenSettings: (projectId: string) => void
  onCreateProject: () => void
}

/**
 * 顶栏项目富切换器（方案 A）：
 * 集成项目搜索、星标置顶、角色徽标、跨项目行内快捷管理（成员/设置）与底部新建入口。
 */
export function ProjectSwitcher({
  projects,
  activeProjectId,
  activeProject,
  loading = false,
  canReadActive,
  canManageActive,
  bugOnly,
  onSelectProject,
  onOpenMembers,
  onOpenSettings,
  onCreateProject,
}: ProjectSwitcherProps) {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [pinnedIds, setPinnedIds] = useState<string[]>(() => readPinnedIds())
  const searchRef = useRef<InputRef>(null)

  const currentProject = useMemo(
    () => activeProject ?? projects.find((project) => normalizeProjectId(project) === activeProjectId),
    [activeProject, activeProjectId, projects],
  )
  const currentId = currentProject ? normalizeProjectId(currentProject) : activeProjectId ?? ''
  const pinnedSet = useMemo(() => new Set(pinnedIds), [pinnedIds])

  useEffect(() => {
    if (!open) return
    const timer = window.setTimeout(() => searchRef.current?.focus(), 20)
    return () => window.clearTimeout(timer)
  }, [open])

  useProjectSwitcherShortcut(() => {
    setOpen((prev) => { if (!prev) setQuery(''); return !prev })
  })

  function closePopover() {
    setOpen(false)
    setQuery('')
  }

  function togglePin(projectId: string) {
    setPinnedIds((prev) => {
      const next = prev.includes(projectId) ? prev.filter((id) => id !== projectId) : [projectId, ...prev]
      writePinnedIds(next)
      return next
    })
  }

  const { pinnedProjects, otherProjects } = useMemo(() => {
    const keyword = query.trim().toLowerCase()
    const matched = keyword
      ? projects.filter((p) => p.name.toLowerCase().includes(keyword) || (p.description ?? '').toLowerCase().includes(keyword))
      : projects
    const pinned: Project[] = []
    const others: Project[] = []
    for (const project of matched) {
      if (pinnedSet.has(normalizeProjectId(project))) pinned.push(project)
      else others.push(project)
    }
    return { pinnedProjects: pinned, otherProjects: others }
  }, [pinnedSet, projects, query])

  const renderRow = (project: Project) => {
    const id = normalizeProjectId(project)
    const isActive = id === activeProjectId
    return (
      <ProjectSwitcherRow
        key={id}
        project={project}
        projectId={id}
        isActive={isActive}
        isPinned={pinnedSet.has(id)}
        canRead={isActive ? canReadActive : hasProjectPermission(project, 'read')}
        canManage={isActive ? canManageActive : hasProjectPermission(project, 'manage')}
        bugOnly={isActive ? bugOnly : isBugOnlyProject(project)}
        onSelect={() => { closePopover(); onSelectProject(id) }}
        onTogglePin={() => togglePin(id)}
        onOpenMembers={() => { closePopover(); onOpenMembers(id) }}
        onOpenSettings={() => { closePopover(); onOpenSettings(id) }}
      />
    )
  }

  const restrictedRole = currentProject?.role === 'developer' || currentProject?.role === 'viewer'
    ? currentProject.role
    : undefined

  return (
    <Popover
      open={open}
      onOpenChange={(nextOpen) => { setOpen(nextOpen); if (!nextOpen) setQuery('') }}
      trigger={['click']}
      placement="bottomLeft"
      arrow={false}
      styles={{ container: { padding: 0, border: '1px solid var(--app-glass-border-strong)', borderRadius: 12, overflow: 'hidden' } }}
      content={
        <div className="w-[360px] max-w-[88vw] overflow-hidden" role="dialog" aria-label="切换项目">
          <div className="border-b border-[var(--app-glass-divider)] p-2.5">
            <Input
              ref={searchRef}
              size="small"
              allowClear
              prefix={<SearchOutlined className="text-[var(--app-shell-text-muted)]" />}
              placeholder="搜索项目名称或描述..."
              aria-label="搜索项目"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              onKeyDown={(event) => { if (event.key === 'Escape') closePopover() }}
            />
          </div>
          <ProjectSwitcherList
            loading={loading}
            query={query}
            pinnedProjects={pinnedProjects}
            otherProjects={otherProjects}
            renderRow={renderRow}
          />
          <ProjectSwitcherFooter
            currentId={currentId}
            canReadActive={canReadActive}
            canManageActive={canManageActive}
            bugOnly={bugOnly}
            onCreate={() => { closePopover(); onCreateProject() }}
            onOpenMembers={() => { closePopover(); onOpenMembers(currentId) }}
            onOpenSettings={() => { closePopover(); onOpenSettings(currentId) }}
          />
        </div>
      }
    >
      <button
        type="button"
        aria-label="当前项目"
        aria-expanded={open}
        aria-haspopup="dialog"
        className={cx(
          'inline-flex h-8 max-w-[240px] cursor-pointer items-center gap-2 rounded-lg border px-2 text-[13px] font-semibold whitespace-nowrap transition-colors',
          open
            ? 'border-[var(--app-accent-border)] bg-[var(--app-accent-surface)] text-[var(--app-accent)]'
            : 'border-transparent bg-transparent text-[var(--mac-glass-text)] hover:border-[var(--button-border)] hover:bg-[var(--button-quiet-hover-bg)]',
        )}
      >
        {currentProject ? <ProjectAvatar id={currentId} name={currentProject.name} size="sm" /> : null}
        <span className="project-switcher-name min-w-0 flex-1 truncate">{currentProject?.name ?? '请选择项目'}</span>
        {restrictedRole ? <ProjectRoleBadge role={restrictedRole} /> : null}
        <DownOutlined
          aria-hidden="true"
          className={cx('shrink-0 text-[10px] text-[var(--app-shell-text-muted)] transition-transform duration-150', open && 'rotate-180')}
        />
      </button>
    </Popover>
  )
}
