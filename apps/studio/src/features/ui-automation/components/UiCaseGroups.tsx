import { AppstoreOutlined, DisconnectOutlined, FolderOpenOutlined, FolderOutlined, WarningOutlined } from '@ant-design/icons'
import type { ReactNode } from 'react'
import { cx } from '@/shared/utils/cx'
import {
  libraryNavItemActiveClass,
  libraryNavItemClass,
  libraryNavItemIdleClass,
  libraryNavListClass,
  libraryNavSectionLabelClass,
  libraryRowMainClass,
  librarySidebarBodyClass,
  librarySidebarHeadClass,
  librarySidebarShellClass,
  librarySidebarTitleClass,
} from '@/shared/utils/libraryClasses'
import type { UiCaseFilters, UiCaseSummary } from '../types'
import { formatUiModuleLabel } from './uiCaseLibraryColumns'

export function UiCaseGroups({ summary, filters, change }: {
  summary?: UiCaseSummary
  filters: UiCaseFilters
  change: (next: UiCaseFilters) => void
}) {
  const groups = [
    { key: 'all', label: '全部 UI 用例', count: summary?.total, icon: <AppstoreOutlined /> },
    { key: 'unbound', label: '未绑定功能用例', count: summary?.unboundCount, icon: <DisconnectOutlined /> },
    { key: 'needs_review', label: '上游变更待复核', count: summary?.needsReviewCount, icon: <WarningOutlined /> },
  ] as const

  const modules = summary?.modules ?? []
  const hasModuleFilter = filters.module !== undefined
  const activeBinding = filters.bindingStatus === 'bound' ? 'all' : (filters.bindingStatus ?? 'all')

  function row(label: string, count: number | undefined, icon: ReactNode, active: boolean, next: UiCaseFilters) {
    return (
      <button
        key={JSON.stringify(next)}
        type="button"
        aria-pressed={active}
        title={label}
        onClick={() => change(next)}
        className={cx(libraryNavItemClass, active ? libraryNavItemActiveClass : libraryNavItemIdleClass)}
      >
        <span className={libraryRowMainClass}>
          <span
            aria-hidden="true"
            className={cx('flex-none text-[15px]', active ? 'text-[var(--srf-accent)]' : 'text-[var(--srf-folder)]')}
          >
            {icon}
          </span>
          <span
            className={cx(
              'min-w-0 overflow-hidden text-ellipsis whitespace-nowrap text-[12px] leading-[18px]',
              active
                ? 'font-semibold text-[var(--srf-accent-strong)]'
                : 'font-medium text-[var(--srf-text-secondary)] group-hover:text-[var(--srf-text)]',
            )}
          >
            {label}
          </span>
        </span>
        <span
          className={cx(
            'flex-none rounded-[4px] px-1.5 py-0.5 font-mono text-[12px] leading-[16px]',
            active ? 'bg-[var(--srf-count-badge)] text-[var(--srf-accent-strong)]' : 'text-[var(--srf-text-secondary)]',
          )}
        >
          {count ?? '–'}
        </span>
      </button>
    )
  }

  return (
    <aside aria-label="UI 用例分组" className={librarySidebarShellClass}>
      <div className={librarySidebarHeadClass}>
        <FolderOpenOutlined className="text-[var(--srf-text-secondary)]" aria-hidden="true" />
        <span className={librarySidebarTitleClass}>用例分组</span>
        <span className="ml-auto rounded-[4px] bg-[var(--srf-chip)] px-1.5 py-0.5 font-mono text-[12px] leading-[16px] text-[var(--srf-text-secondary)]">
          {summary?.total ?? '–'}
        </span>
      </div>
      <nav className={librarySidebarBodyClass} aria-label="分组与模块筛选">
        <div className={libraryNavListClass}>
          {groups.map(group =>
            row(
              group.label,
              group.count,
              group.icon,
              !hasModuleFilter && activeBinding === group.key,
              { bindingStatus: group.key, module: undefined },
            ),
          )}
          <p className={libraryNavSectionLabelClass}>业务模块</p>
          {modules.length === 0 ? (
            <p className="m-0 px-2.5 py-1 text-[12px] leading-[18px] text-[var(--srf-text-secondary)]">暂无业务模块</p>
          ) : (
            modules.map(module => {
              const active = hasModuleFilter && filters.module === module.name
              return row(
                formatUiModuleLabel(module.name),
                module.count,
                active ? <FolderOpenOutlined /> : <FolderOutlined />,
                active,
                { module: module.name, bindingStatus: undefined },
              )
            })
          )}
        </div>
      </nav>
    </aside>
  )
}
