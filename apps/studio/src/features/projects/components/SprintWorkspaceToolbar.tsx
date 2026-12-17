import dayjs from 'dayjs'
import type { ReactNode } from 'react'
import type { Sprint } from '@/domain/projects/types'
import { cx } from '@/shared/utils/cx'
import { pickEndTime, pickStartTime } from '@/utils/format'
import { sprintStatusPillBaseClass, sprintToolbarLeftClass } from '../utils/sprintSurfaceClasses'

export type SprintWorkspaceView = 'requirements' | 'metrics'

const STATUS_STYLE: Record<string, { label: string; toneClass: string }> = {
  running: { label: '进行中', toneClass: 'tone-blue' },
  planned: { label: '未开始', toneClass: 'tone-slate' },
  completed: { label: '已完成', toneClass: 'tone-green' },
}

function formatDateCycle(sprint?: Sprint) {
  const startRaw = sprint ? pickStartTime(sprint) : undefined
  const endRaw = sprint ? pickEndTime(sprint) : undefined
  const start = startRaw && dayjs(startRaw).isValid() ? dayjs(startRaw).format('YYYY-MM-DD') : ''
  const end = endRaw && dayjs(endRaw).isValid() ? dayjs(endRaw).format('YYYY-MM-DD') : ''
  if (start && end) return `${start} ~ ${end}`
  return start || end || ''
}

function segmentedTabClass(active: boolean) {
  return cx(
    'sprint-workspace-tab cursor-pointer appearance-none rounded-[6px] border-0 px-2.5 py-1 text-[12px] leading-[18px] transition-colors',
    active
      ? 'bg-[var(--srf-card)] font-semibold text-[var(--srf-accent-strong)] shadow-[0_1px_2px_var(--srf-shadow-color)]'
      : 'bg-transparent font-normal text-[var(--srf-text-muted)] hover:text-[var(--srf-text)]',
  )
}

export function SprintWorkspaceToolbar({
  sprint,
  activeView,
  requirementTotal,
  extraMeta,
  actions,
  onChangeView,
}: {
  sprint?: Sprint
  activeView: SprintWorkspaceView
  requirementTotal: number
  extraMeta?: ReactNode
  actions?: ReactNode
  onChangeView: (view: SprintWorkspaceView) => void
}) {
  const status = STATUS_STYLE[sprint?.status ?? ''] ?? { label: sprint?.status || '未知状态', toneClass: 'tone-slate' }
  const cycleCopy = formatDateCycle(sprint)

  return (
    <section className="tp-list-toolbar sprint-workspace-toolbar" aria-label="当前迭代工具栏">
      <div className="flex w-full flex-wrap items-center justify-between gap-3">
        <div className={sprintToolbarLeftClass}>
          <h1 className="tp-list-title m-0 truncate text-[15px] font-semibold leading-6" title={sprint?.name || '迭代与需求'}>
            {sprint?.name || '迭代与需求'}
          </h1>
          {sprint ? (
            <span className={cx(sprintStatusPillBaseClass, status.toneClass)}>
              <span className="h-[5px] w-[5px] flex-none rounded-full bg-current" aria-hidden="true" />
              {status.label}
            </span>
          ) : null}
          {cycleCopy ? (
            <span className="hidden whitespace-nowrap text-[12px] leading-[18px] tabular-nums text-[var(--srf-text-muted)] md:inline">
              {cycleCopy}
            </span>
          ) : null}
          {extraMeta}
        </div>

        <div className="ml-auto flex flex-wrap items-center justify-end gap-2 max-narrow:ml-0">
          {sprint ? (
            <div
              role="tablist"
              aria-label="迭代视图切换"
              className="inline-flex items-center rounded-[8px] border border-[var(--srf-card-border)] bg-[var(--app-shell-bg)] p-0.5"
            >
              <button
                type="button"
                role="tab"
                aria-selected={activeView === 'requirements'}
                onClick={() => onChangeView('requirements')}
                className={segmentedTabClass(activeView === 'requirements')}
              >
                需求 ({requirementTotal})
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={activeView === 'metrics'}
                onClick={() => onChangeView('metrics')}
                className={segmentedTabClass(activeView === 'metrics')}
              >
                质量看板
              </button>
            </div>
          ) : null}
          {actions}
        </div>
      </div>
    </section>
  )
}
