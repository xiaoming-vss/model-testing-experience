export const sprintPanelCardClass = 'overflow-hidden rounded-[12px] border border-[var(--srf-card-border)] bg-[var(--srf-card)]'

export const sprintCardHeaderClass = 'flex flex-wrap items-center justify-between gap-2 border-b border-[var(--srf-divider)] px-4 py-3'

export const sprintCardTitleClass = 'm-0 text-[14px] font-semibold leading-5 text-[var(--srf-text)]'

export const sprintCountBadgeClass = 'inline-flex items-center rounded-full bg-[var(--srf-card-meta-bg)] px-2 py-0.5 text-[12px] leading-[18px] tabular-nums text-[var(--srf-text-muted)]'

export const sprintInlineGroupClass = 'flex flex-wrap items-center gap-2'

export const sprintToolbarLeftClass = 'flex min-w-0 flex-wrap items-center gap-2'

export const sprintCardTitleGroupClass = 'flex items-center gap-2'

export const sprintValueRowClass = 'flex items-baseline justify-between gap-2'

export const sprintLegendDotItemClass = 'inline-flex items-center gap-1.5'

export const sprintMetaTextClass = 'text-[12px] leading-[18px] text-[var(--srf-text-muted)]'

export const sprintMetaNumClass = 'text-[12px] leading-[18px] tabular-nums text-[var(--srf-text-muted)]'

export const sprintMutedUnitClass = 'text-[12px] text-[var(--srf-text-muted)]'

export const sprintStrongTextClass = 'font-semibold text-[var(--srf-text)]'

export const sprintSecondaryStrongClass = 'font-semibold text-[var(--srf-text-secondary)]'

export const sprintEmptyHeadingClass = 'text-[13px] font-medium text-[var(--srf-text)]'

export const sprintSubValueStrongClass = 'text-[13px] font-semibold text-[var(--srf-text)]'

export const sprintTypeNameGroupClass = 'flex min-w-0 items-center gap-2.5'

export const sprintStackGap2Class = 'flex flex-col gap-2'

export const sprintStackGap3Class = 'flex flex-col gap-3'

export const sprintOverviewStackClass = 'flex min-h-full min-w-0 flex-1 flex-col gap-4'

export const sprintTwoColGridClass = 'grid grid-cols-1 gap-4 xl:grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)]'

export const sprintWorkspaceLayoutClass =
  'grid min-h-0 flex-1 grid-cols-[284px_minmax(0,1fr)] gap-3 overflow-hidden max-[1080.01px]:grid-cols-1'

export const sprintWorkspaceLayoutCollapsedClass =
  'grid min-h-0 flex-1 grid-cols-[54px_minmax(0,1fr)] gap-3 overflow-hidden max-[1080.01px]:grid-cols-1'

export const sprintSidebarShellClass =
  'flex min-h-0 flex-col overflow-hidden rounded-[var(--srf-radius-card)] border border-[var(--srf-card-border)] bg-[var(--srf-card)] shadow-[0_1px_2px_var(--srf-shadow-color)] max-[1080.01px]:max-h-[300px]'

export const sprintSidebarFootClass =
  'flex flex-none items-center gap-2 border-t border-[var(--srf-divider)] bg-[var(--srf-hover)] px-3 py-2'

export const sprintStatusPillBaseClass =
  'inline-flex flex-none items-center gap-[5px] whitespace-nowrap rounded-full border border-[var(--srf-tone-border,var(--srf-card-border))] bg-[var(--srf-tone-bg,var(--srf-chip))] px-2 py-0.5 text-[12px] font-medium leading-4 text-[var(--srf-tone-text,var(--srf-chip-text))]'

const TIMELINE_STATUS_META: Record<string, { label: string; toneClass: string; dotClass: string }> = {
  running: {
    label: '进行中',
    toneClass: 'text-[var(--srf-accent)]',
    dotClass: 'bg-[var(--srf-accent)]',
  },
  planned: {
    label: '未开始',
    toneClass: 'text-[var(--app-result-warning-text)]',
    dotClass: 'bg-[var(--app-result-pending)]',
  },
  completed: {
    label: '已完成',
    toneClass: 'text-[var(--app-result-success-text)]',
    dotClass: 'bg-[var(--app-result-success)]',
  },
}

export function sprintTimelineStatusMeta(status: string) {
  return TIMELINE_STATUS_META[status] ?? {
    label: status || '未知状态',
    toneClass: 'text-[var(--srf-text-muted)]',
    dotClass: 'bg-[var(--srf-text-muted)]',
  }
}

export function sprintPassRateClass(rate: number | null) {
  if (rate === null) return 'text-[var(--srf-text-muted)]'
  if (rate >= 95) return 'text-[var(--app-result-success-text)]'
  return rate >= 80 ? 'text-[var(--srf-text)]' : 'text-[var(--app-result-warning-text)]'
}
