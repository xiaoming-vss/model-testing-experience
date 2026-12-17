import { DownOutlined, MenuFoldOutlined, MenuUnfoldOutlined, RightOutlined } from '@ant-design/icons'
import { Alert, Button, Popconfirm, Skeleton, Tooltip } from 'antd'
import { useState } from 'react'
import { ProjectActionButton } from '@/domain/projects/components/ProjectActionButton'
import type { Sprint } from '@/domain/projects/types'
import { cx } from '@/shared/utils/cx'
import { getErrorMessage, normalizeSprintId } from '@/utils/format'
import {
  sprintSidebarFootClass,
  sprintSidebarShellClass,
  sprintTimelineStatusMeta,
} from '../utils/sprintSurfaceClasses'
import { SprintTimelineCard } from './SprintTimelineCard'

function CollapsedSprintRail({
  sprints,
  selectedSprintId,
  countFor,
  onSelectSprint,
}: {
  sprints: Sprint[]
  selectedSprintId?: string
  countFor: (sprint: Sprint) => number
  onSelectSprint: (sprintId: string) => void
}) {
  return (
    <div className="app-scrollbar-overlay flex min-h-0 flex-1 flex-col items-center gap-1.5 overflow-auto p-2 max-[1080.01px]:flex-row" role="listbox" aria-label="迭代快捷切换">
      {sprints.map((sprint, index) => {
        const id = normalizeSprintId(sprint)
        const selected = id === selectedSprintId
        const status = sprintTimelineStatusMeta(sprint.status)
        const rateLabel = typeof sprint.passRate === 'number' ? ` · 通过率 ${sprint.passRate}%` : ''
        return (
          <Tooltip key={id} placement="right" title={`${sprint.name}（${status.label} · ${countFor(sprint)} 需求${rateLabel}）`}>
            <button
              type="button"
              role="option"
              aria-selected={selected}
              aria-label={sprint.name}
              onClick={() => onSelectSprint(id)}
              className={cx(
                'relative flex h-9 w-9 flex-none cursor-pointer appearance-none items-center justify-center rounded-[8px] border font-mono text-[12px] font-semibold transition-colors',
                selected
                  ? 'border-[var(--srf-accent-border)] bg-[var(--srf-accent-soft)] text-[var(--srf-accent-strong)]'
                  : 'border-transparent bg-transparent text-[var(--srf-text-secondary)] hover:bg-[var(--srf-hover)] hover:text-[var(--srf-text)]',
              )}
            >
              <span>{`S${sprints.length - index}`}</span>
              <span className={cx('absolute top-1 right-1 h-1.5 w-1.5 rounded-full', status.dotClass)} aria-hidden="true" />
            </button>
          </Tooltip>
        )
      })}
    </div>
  )
}

function SidebarFooter({
  collapsed,
  selectedSprint,
  selectedSprintId,
  deletingId,
  onCreateSprint,
  onDeleteSprint,
}: {
  collapsed: boolean
  selectedSprint?: Sprint
  selectedSprintId?: string
  deletingId?: string
  onCreateSprint: () => void
  onDeleteSprint: (sprintId: string) => void
}) {
  return (
    <div className={cx(sprintSidebarFootClass, collapsed ? 'justify-center px-2' : 'justify-between')}>
      {collapsed ? (
        <ProjectActionButton action="write" operation="create" iconOnly onClick={onCreateSprint}>
          新建迭代
        </ProjectActionButton>
      ) : (
        <>
          <ProjectActionButton action="write" operation="create" type="text" size="small" className="px-0 text-xs" onClick={onCreateSprint}>
            新建迭代
          </ProjectActionButton>
          {selectedSprint ? (
            <Popconfirm
              title={`确认删除迭代「${selectedSprint.name}」？`}
              okText="删除"
              cancelText="取消"
              okButtonProps={{ danger: true, loading: deletingId === selectedSprintId }}
              onConfirm={() => selectedSprintId && onDeleteSprint(selectedSprintId)}
            >
              <ProjectActionButton
                action="write"
                operation="delete"
                iconOnly
                aria-label="删除当前迭代"
                loading={deletingId === selectedSprintId}
              >
                删除迭代
              </ProjectActionButton>
            </Popconfirm>
          ) : null}
        </>
      )}
    </div>
  )
}

function ExpandedSprintList({
  activeGroup,
  completedGroup,
  completedCollapsed,
  selectedSprintId,
  loading,
  error,
  countFor,
  onToggleCompleted,
  onSelectSprint,
  onEditSprint,
  onRetry,
}: {
  activeGroup: Sprint[]
  completedGroup: Sprint[]
  completedCollapsed: boolean
  selectedSprintId?: string
  loading: boolean
  error: unknown
  countFor: (sprint: Sprint) => number
  onToggleCompleted: () => void
  onSelectSprint: (sprintId: string) => void
  onEditSprint: (sprint: Sprint) => void
  onRetry: () => void
}) {
  return (
    <div className="app-scrollbar-overlay min-h-0 flex-1 space-y-3 overflow-auto p-2.5" role="listbox" aria-label="迭代列表">
      {error ? (
        <Alert
          showIcon
          type="error"
          title="迭代加载失败"
          description={getErrorMessage(error)}
          action={<Button size="small" onClick={onRetry}>重试</Button>}
        />
      ) : loading ? (
        <Skeleton active title={false} paragraph={{ rows: 4 }} />
      ) : activeGroup.length === 0 && completedGroup.length === 0 ? (
        <p className="m-0 py-8 text-center text-[12px] leading-[18px] text-[var(--srf-text-muted)]">
          暂无迭代，点击下方新建
        </p>
      ) : (
        <>
          {activeGroup.length > 0 ? (
            <div className="space-y-2">
              <div className="px-1 text-[12px] font-medium leading-[18px] text-[var(--srf-text-muted)]">
                进行中 / 规划中 ({activeGroup.length})
              </div>
              {activeGroup.map(sprint => {
                const id = normalizeSprintId(sprint)
                return (
                  <SprintTimelineCard
                    key={id}
                    sprint={sprint}
                    selected={id === selectedSprintId}
                    requirementCount={countFor(sprint)}
                    onSelect={() => onSelectSprint(id)}
                    onEdit={() => onEditSprint(sprint)}
                  />
                )
              })}
            </div>
          ) : null}

          {completedGroup.length > 0 ? (
            <div className="space-y-2">
              <button
                type="button"
                aria-expanded={!completedCollapsed}
                onClick={onToggleCompleted}
                className="flex w-full cursor-pointer appearance-none items-center justify-between rounded-[6px] border-0 bg-transparent px-1 py-0.5 text-[12px] font-medium leading-[18px] text-[var(--srf-text-muted)] transition-colors hover:text-[var(--srf-text)]"
              >
                <span>已完成 ({completedGroup.length})</span>
                {completedCollapsed ? <RightOutlined className="text-[10px]" /> : <DownOutlined className="text-[10px]" />}
              </button>
              {!completedCollapsed ? completedGroup.map(sprint => {
                const id = normalizeSprintId(sprint)
                return (
                  <SprintTimelineCard
                    key={id}
                    sprint={sprint}
                    selected={id === selectedSprintId}
                    requirementCount={countFor(sprint)}
                    onSelect={() => onSelectSprint(id)}
                    onEdit={() => onEditSprint(sprint)}
                  />
                )
              }) : null}
            </div>
          ) : null}
        </>
      )}
    </div>
  )
}

export function SprintTimelineSidebar({
  sprints,
  selectedSprintId,
  activeRequirementTotal,
  collapsed,
  loading,
  error,
  deletingId,
  onToggleCollapse,
  onSelectSprint,
  onCreateSprint,
  onEditSprint,
  onDeleteSprint,
  onRetry,
}: {
  sprints: Sprint[]
  selectedSprintId?: string
  activeRequirementTotal?: number
  collapsed: boolean
  loading: boolean
  error: unknown
  deletingId?: string
  onToggleCollapse: () => void
  onSelectSprint: (sprintId: string) => void
  onCreateSprint: () => void
  onEditSprint: (sprint: Sprint) => void
  onDeleteSprint: (sprintId: string) => void
  onRetry: () => void
}) {
  const [completedCollapsed, setCompletedCollapsed] = useState(false)

  const activeGroup = [
    ...sprints.filter(sprint => sprint.status === 'running'),
    ...sprints.filter(sprint => sprint.status !== 'running' && sprint.status !== 'completed'),
  ]
  const completedGroup = sprints.filter(sprint => sprint.status === 'completed')
  const orderedAll = [...activeGroup, ...completedGroup]
  const selectedSprint = sprints.find(sprint => normalizeSprintId(sprint) === selectedSprintId)

  const countFor = (sprint: Sprint) => {
    const id = normalizeSprintId(sprint)
    if (id && id === selectedSprintId && typeof activeRequirementTotal === 'number') {
      return activeRequirementTotal
    }
    return sprint.requirementCount ?? 0
  }

  return (
    <aside aria-label="迭代时间线" className={`sprint-timeline-sidebar ${sprintSidebarShellClass}`}>
      <div className={cx('flex flex-none items-center border-b border-[var(--srf-divider)] px-3 py-2.5', collapsed ? 'justify-center' : 'justify-between gap-2')}>
        {!collapsed ? (
          <div className="sprint-timeline-title flex min-w-0 items-center gap-1.5">
            <span className="truncate text-[13px] font-semibold leading-[18px] text-[var(--srf-text)]">迭代时间线</span>
            <span className="rounded-[4px] bg-[var(--srf-chip)] px-1.5 py-0.5 font-mono text-[12px] leading-4 text-[var(--srf-text-secondary)]">
              {sprints.length}
            </span>
          </div>
        ) : null}
        <Tooltip title={collapsed ? '展开迭代栏' : '折叠迭代栏'}>
          <button
            type="button"
            aria-label={collapsed ? '展开迭代栏' : '折叠迭代栏'}
            aria-expanded={!collapsed}
            onClick={onToggleCollapse}
            className="inline-flex h-7 w-7 flex-none cursor-pointer appearance-none items-center justify-center rounded-[var(--srf-radius-control)] border-0 bg-transparent text-[var(--srf-text-secondary)] transition-colors hover:bg-[var(--srf-hover)] hover:text-[var(--srf-text)]"
          >
            {collapsed ? <MenuUnfoldOutlined /> : <MenuFoldOutlined />}
          </button>
        </Tooltip>
      </div>

      {collapsed ? (
        <CollapsedSprintRail
          sprints={orderedAll}
          selectedSprintId={selectedSprintId}
          countFor={countFor}
          onSelectSprint={onSelectSprint}
        />
      ) : (
        <ExpandedSprintList
          activeGroup={activeGroup}
          completedGroup={completedGroup}
          completedCollapsed={completedCollapsed}
          selectedSprintId={selectedSprintId}
          loading={loading}
          error={error}
          countFor={countFor}
          onToggleCompleted={() => setCompletedCollapsed(prev => !prev)}
          onSelectSprint={onSelectSprint}
          onEditSprint={onEditSprint}
          onRetry={onRetry}
        />
      )}

      <SidebarFooter
        collapsed={collapsed}
        selectedSprint={selectedSprint}
        selectedSprintId={selectedSprintId}
        deletingId={deletingId}
        onCreateSprint={onCreateSprint}
        onDeleteSprint={onDeleteSprint}
      />
    </aside>
  )
}
