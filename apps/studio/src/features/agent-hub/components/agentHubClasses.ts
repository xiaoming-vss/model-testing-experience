/**
 * Agent 接入中心页面 utility 类串。
 * 遵循 Studio 元素库 / 卡片页双栏骨架（12px 页面边距、左侧分组导航卡 + 右侧 ListSurface 面板），
 * 颜色全部消费 --srf-* 与 --app-* 语义 token，集中声明避免跨文件重复 utility 串（ADR 0004）。
 */

export const agentHubPageClass =
  'workbench-page tp-surface tp-list-surface flex min-h-0 flex-1 flex-col px-[var(--app-page-gutter)] pt-3 pb-4'

export const agentHubGridClass =
  'grid min-h-0 flex-1 grid-cols-[232px_minmax(0,1fr)] gap-3 overflow-hidden max-[960.01px]:grid-cols-1 max-[960.01px]:grid-rows-[auto_minmax(0,1fr)]'

export const agentSidebarCardClass =
  'flex min-h-0 flex-col overflow-hidden rounded-[var(--srf-radius-card)] border border-[var(--srf-card-border)] bg-[var(--srf-card)] max-[960.01px]:max-h-[260px]'

export const agentSidebarHeadClass =
  'flex flex-none items-center justify-between gap-2 border-b border-[var(--srf-divider)] px-3.5 py-3'

export const agentSidebarBodyClass =
  'min-h-0 flex-1 overflow-auto px-2.5 py-2.5'

export const agentSidebarGroupLabelClass =
  'm-0 px-2.5 pt-2 pb-1 text-[11.5px] font-semibold text-[var(--srf-text-muted)] first:pt-0'

export const agentSidebarNavListClass = 'flex flex-col gap-0.5'

export const agentSidebarNavItemClass =
  'flex h-[34px] w-full cursor-pointer items-center justify-between gap-2 rounded-[8px] border border-transparent bg-transparent px-2.5 text-left text-[13px] font-medium text-[var(--srf-text-secondary)] transition-colors hover:bg-[var(--srf-hover)] hover:text-[var(--srf-text)] disabled:cursor-not-allowed disabled:opacity-50'

export const agentSidebarNavItemActiveClass =
  'border-[var(--srf-accent-border)] bg-[var(--srf-accent-soft)] font-semibold text-[var(--srf-accent)] hover:bg-[var(--srf-accent-soft)] hover:text-[var(--srf-accent)]'

export const agentSidebarNavLabelClass = 'flex min-w-0 items-center gap-2'

export const agentSidebarCountClass =
  'rounded-[4px] bg-[var(--srf-chip)] px-1.5 py-0.5 font-mono text-[11px] leading-4 text-[var(--srf-text-secondary)] tabular-nums'

export const agentSidebarCountActiveClass =
  'bg-[var(--srf-count-badge)] font-semibold text-[var(--srf-accent)]'

export const agentSidebarFootClass =
  'flex flex-none items-start gap-2 border-t border-[var(--srf-divider)] bg-[var(--srf-hover)] px-3 py-2.5 text-[11.5px] leading-[18px] text-[var(--srf-text-secondary)]'

export const agentToolbarLeftClass = 'flex min-w-0 flex-wrap items-center gap-2.5'

export const agentToolbarRightClass = 'ml-auto flex flex-none flex-wrap items-center gap-2'

export const agentCardBoardScrollClass = 'bg-[var(--app-board-gradient)]'

export const agentGrantIdMonoClass =
  'block truncate font-mono text-[11.5px] leading-[18px] text-[var(--srf-text-muted)]'

export const agentSectionSurfaceClass =
  'rounded-[10px] border border-[var(--srf-card-border)] bg-[var(--srf-card-meta-bg)] p-3.5'

export const agentMatrixProjectClass =
  'm-0 rounded-[10px] border border-[var(--srf-card-border)] bg-[var(--srf-card-meta-bg)] p-3.5'

export const agentMatrixGroupGridClass =
  'grid grid-cols-1 gap-2.5 md:grid-cols-2 xl:grid-cols-4'

export const agentMatrixGroupBoxClass =
  'rounded-[8px] border border-[var(--srf-divider)] bg-[var(--srf-card)] p-2.5'

export const agentInstallLayoutClass =
  'grid grid-cols-1 items-start gap-4 xl:grid-cols-12'

export const agentDigestBoxClass =
  'break-all rounded-[8px] border border-[var(--srf-divider)] bg-[var(--srf-card)] px-2.5 py-2 font-mono text-[11.5px] leading-[18px] text-[var(--srf-text-secondary)]'

export const agentStackSmClass = 'flex flex-col gap-1.5'
export const agentStackMdClass = 'flex flex-col gap-2.5'
export const agentStackLgClass = 'flex flex-col gap-3'
export const agentStackXlClass = 'flex flex-col gap-4'

export const agentRowGap1Class = 'flex items-center gap-1'
export const agentRowGap2Class = 'flex items-center gap-2'
export const agentRowWrapGap1Class = 'flex flex-wrap items-center gap-1'
export const agentRowWrapGap15Class = 'flex flex-wrap items-center gap-1.5'
export const agentRowWrapGap2Class = 'flex flex-wrap items-center gap-2'
export const agentRowWrapGap25Class = 'flex flex-wrap items-center gap-2.5'
export const agentRowWrapGap3Class = 'flex flex-wrap items-center gap-3'

export const agentBetweenGap2Class = 'flex items-center justify-between gap-2'
export const agentBetweenGap3Class = 'flex items-center justify-between gap-3'
export const agentBetweenWrapGap2Class = 'flex flex-wrap items-center justify-between gap-2'
export const agentBetweenWrapGap3Class = 'flex flex-wrap items-center justify-between gap-3'
export const agentSectionHeadClass = 'mb-2.5 flex flex-wrap items-center justify-between gap-2'
export const agentSectionHeadTightClass = 'mb-2.5 flex items-center justify-between gap-2'

export const agentHeadingSmClass = 'm-0 text-[13.5px] font-semibold text-[var(--srf-text)]'
export const agentGroupTitleClass = 'text-[12px] font-semibold text-[var(--srf-text-secondary)]'
export const agentSecondaryTextClass = 'text-[12px] text-[var(--srf-text-secondary)]'
export const agentTabularMetaClass = 'text-[12px] tabular-nums text-[var(--srf-text-secondary)]'
export const agentStrongTextClass = 'font-semibold text-[var(--srf-text)]'
export const agentMediumTextClass = 'font-medium text-[var(--srf-text)]'
