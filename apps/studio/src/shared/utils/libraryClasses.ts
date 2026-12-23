export const libraryPageClass =
  'workbench-page tp-surface tp-list-surface flex min-h-0 flex-1 flex-col px-[var(--app-page-gutter)] pt-3 pb-4'

export const libraryLayoutClass =
  'grid min-h-0 flex-1 grid-cols-[var(--app-sidebar-width)_minmax(0,1fr)] gap-3 overflow-hidden max-[1180.01px]:grid-cols-1'

export const libraryBoardClass = 'tp-board flex min-h-0 flex-1 flex-col'

export const libraryCardShellClass =
  'flex min-h-0 flex-col overflow-hidden rounded-[var(--srf-radius-card)] border border-[var(--srf-card-border)] bg-[var(--srf-card)] shadow-[0_1px_2px_var(--srf-shadow-color)]'

export const libraryToolbarGroupClass = 'flex min-w-0 flex-wrap items-center gap-2'

export const libraryToolbarActionsClass = 'flex flex-none flex-wrap items-center gap-2'

export const libraryQuickBarClass =
  'tp-quickbar flex flex-none flex-wrap items-center justify-between gap-2 border-b border-[var(--srf-divider)] px-4 py-2.5'

export const libraryNameButtonClass =
  'min-w-0 cursor-pointer truncate border-0 bg-transparent p-0 text-left text-[13px] leading-[24px] text-[var(--app-list-name)] hover:text-[var(--app-list-name-hover)] hover:underline'

export const librarySidebarShellClass = `${libraryCardShellClass} max-[1180.01px]:max-h-[420px]`

export const librarySidebarBodyClass = 'min-h-0 flex-1 overflow-auto px-3 pt-2.5 pb-3'

export const libraryNavSectionLabelClass =
  'mx-0 mt-2 mb-1 px-2.5 text-[12px] font-semibold text-[var(--srf-text-secondary)]'

export const librarySearchClass = 'w-72 max-w-full'

export const librarySidebarHeadClass =
  'flex flex-none items-center gap-1.5 border-b border-[var(--srf-divider)] p-3'

export const librarySidebarTitleClass = 'text-[12px] font-bold leading-[18px] text-[var(--srf-text)]'

export const libraryNavListClass = 'flex flex-col gap-0.5'

export const libraryNavItemClass =
  'group flex w-full cursor-pointer appearance-none items-center justify-between gap-2 rounded-[var(--srf-radius-control)] border border-transparent px-2.5 py-1.5 text-left font-[inherit] text-inherit transition-colors'

export const libraryNavItemActiveClass = 'border-[var(--srf-accent-border)] bg-[var(--srf-accent-soft)]'

export const libraryNavItemIdleClass = 'bg-transparent hover:bg-[var(--srf-hover)]'

export const libraryRowMainClass = 'flex min-w-0 items-center gap-2'

export const libraryMetaTextClass = 'text-[12px] text-[var(--srf-text-secondary)]'

export const libraryChipsGroupClass = 'flex flex-wrap items-center gap-1'

export const libraryMonoCellClass = 'font-mono text-[12px]'
