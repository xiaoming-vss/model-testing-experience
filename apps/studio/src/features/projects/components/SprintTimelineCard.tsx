import dayjs from 'dayjs'
import { ProjectActionButton } from '@/domain/projects/components/ProjectActionButton'
import type { Sprint } from '@/domain/projects/types'
import { cx } from '@/shared/utils/cx'
import { pickEndTime, pickStartTime } from '@/utils/format'
import { sprintTimelineStatusMeta } from '../utils/sprintSurfaceClasses'

function shortRange(sprint: Sprint) {
  const startRaw = pickStartTime(sprint)
  const endRaw = pickEndTime(sprint)
  const start = startRaw && dayjs(startRaw).isValid() ? dayjs(startRaw).format('MM/DD') : ''
  const end = endRaw && dayjs(endRaw).isValid() ? dayjs(endRaw).format('MM/DD') : ''
  if (start && end) return `${start} ~ ${end}`
  return start || end || '—'
}

function passBarFillClass(passRate: number) {
  if (passRate >= 95) return 'bg-[var(--app-result-success)]'
  return passRate < 80 ? 'bg-[var(--app-result-pending)]' : 'bg-[var(--srf-accent)]'
}

export function SprintTimelineCard({
  sprint,
  selected,
  requirementCount,
  onSelect,
  onEdit,
}: {
  sprint: Sprint
  selected: boolean
  requirementCount: number
  onSelect: () => void
  onEdit: () => void
}) {
  const status = sprintTimelineStatusMeta(sprint.status)
  const passRate = typeof sprint.passRate === 'number' ? sprint.passRate : null
  const clampedRate = passRate === null ? 0 : Math.max(0, Math.min(100, passRate))

  return (
    <div
      role="option"
      aria-selected={selected}
      tabIndex={0}
      onClick={onSelect}
      onKeyDown={(event) => {
        if (event.target !== event.currentTarget) return
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault()
          onSelect()
        }
      }}
      className={cx(
        'sprint-timeline-card group w-full cursor-pointer rounded-[10px] border p-3 text-left transition-colors focus-visible:outline-2 focus-visible:outline-[var(--srf-accent)]',
        selected
          ? 'border-[var(--srf-accent-border)] bg-[var(--srf-accent-soft)]'
          : 'border-[var(--srf-card-border)] bg-[var(--srf-card)] hover:bg-[var(--srf-hover)]',
      )}
    >
      <div className="sprint-timeline-card-head flex items-center justify-between gap-2">
        <span
          className={cx(
            'min-w-0 flex-1 truncate text-[13px] font-semibold leading-[18px]',
            selected ? 'text-[var(--srf-accent-strong)]' : 'text-[var(--srf-text)]',
          )}
          title={sprint.name}
        >
          {sprint.name}
        </span>
        <div className="flex flex-none items-center gap-1">
          <span
            className="hidden group-hover:inline-flex group-focus-within:inline-flex"
            onClick={(event) => event.stopPropagation()}
          >
            <ProjectActionButton action="write" operation="edit" iconOnly onClick={onEdit}>
              编辑迭代
            </ProjectActionButton>
          </span>
          <span className={cx('inline-flex items-center gap-1 whitespace-nowrap text-[12px] leading-4', status.toneClass)}>
            <span className={cx('h-1.5 w-1.5 flex-none rounded-full', status.dotClass)} aria-hidden="true" />
            {status.label}
          </span>
        </div>
      </div>

      <div className="mt-1.5 flex items-center justify-between gap-2 text-[12px] leading-[18px] tabular-nums text-[var(--srf-text-muted)]">
        <span className="truncate">{shortRange(sprint)}</span>
        <span className="flex-none font-medium text-[var(--srf-text-secondary)]">{requirementCount} 需求</span>
      </div>

      <div className="mt-2 flex items-center gap-2">
        <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-[var(--app-progress-track)]">
          {passRate !== null && clampedRate > 0 ? (
            <span className={cx('block h-full rounded-full', passBarFillClass(passRate))} style={{ width: `${clampedRate}%` }} />
          ) : null}
        </div>
        <span className="flex-none text-[12px] leading-4 tabular-nums text-[var(--srf-text-muted)]">
          {passRate === null ? '无执行' : `${passRate}%`}
        </span>
      </div>
    </div>
  )
}
