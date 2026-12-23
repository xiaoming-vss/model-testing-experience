/**
 * 元素库页面的 utility 串。
 *
 * 这个页面按用例库的版面语法拆分（工具栏条 + 分组卡片 + 列表卡片），
 * 卡片外壳、快速过滤条和导航行在这一处声明，组件里只引用常量，
 * 避免同一串 utility 在多个组件重复（ADR 0004）。
 * 颜色只消费 --srf-* 与 --app-* 角色 token。
 */

export const elementSidebarHeadClass = 'flex flex-none items-center gap-1.5 border-b border-[var(--srf-divider)] p-3'

export const elementSidebarTitleClass = 'text-[12px] font-bold leading-[18px] text-[var(--srf-text)]'

export const elementNavListClass = 'flex flex-col gap-0.5'

export const elementSidebarFootClass =
  'flex flex-none items-center gap-2 border-t border-[var(--srf-divider)] bg-[var(--srf-hover)] px-3 py-2'

export const elementQuickBarMainClass = 'flex min-w-0 flex-wrap items-center gap-2'

export const elementStatusChipsClass = 'flex flex-wrap items-center gap-1'

export const elementScopeTitleClass =
  'min-w-0 overflow-hidden text-ellipsis whitespace-nowrap text-[13px] font-semibold text-[var(--srf-text)]'

export const elementRouteChipClass =
  'flex-none rounded-[4px] border border-[var(--srf-card-border)] bg-[var(--srf-chip)] px-1.5 py-0.5 font-mono text-[12px] leading-[16px] text-[var(--srf-text-secondary)]'

export const elementMetaTextClass = 'text-[12px] text-[var(--srf-text-secondary)]'

export const elementCountStrongClass = 'font-semibold text-[var(--srf-text)]'

export const elementTableScrollClass = 'flex flex-auto min-h-0 flex-col p-4'

export const elementLocatorChipClass =
  'inline-block min-w-[92px] rounded-[4px] border border-[var(--srf-card-border)] bg-[var(--srf-chip)] px-1.5 text-center font-mono text-[12px] font-semibold leading-[18px] text-[var(--srf-text-secondary)]'

export const elementNameIconClass =
  'flex h-[22px] w-[22px] flex-none items-center justify-center rounded-[6px] bg-[var(--srf-chip)] text-[var(--srf-text-secondary)]'

export const elementNameIconParameterizedClass = 'bg-[var(--srf-accent-soft)] text-[var(--srf-accent)]'
