import { FolderOutlined, AppstoreOutlined, DisconnectOutlined, WarningOutlined } from '@ant-design/icons'
import type { UiCaseSummary, UiCaseFilters } from '../types'
import { librarySidebarShellClass, librarySidebarBodyClass, libraryNavSectionLabelClass } from '@/shared/utils/libraryClasses'

export function UiCaseGroups({ summary, filters, change }: {
  summary?: UiCaseSummary; filters: UiCaseFilters; change: (next: UiCaseFilters) => void
}) {
  const groups = [
    { key: 'all', label: '全部 UI 用例', count: summary?.total, icon: <AppstoreOutlined /> },
    { key: 'unbound', label: '未绑定功能用例', count: summary?.unboundCount, icon: <DisconnectOutlined /> },
    { key: 'needs_review', label: '上游变更待复核', count: summary?.needsReviewCount, icon: <WarningOutlined /> },
  ] as const
  function row(label: string, count: number | undefined, icon: React.ReactNode, active: boolean, next: UiCaseFilters) {
    return <button key={JSON.stringify(next)} type="button" aria-pressed={active} onClick={() => change(next)}
      className={`flex w-full items-center gap-2 rounded-lg border px-2.5 py-2 text-left text-[13px] ${active
        ? 'border-[var(--srf-accent-border)] bg-[var(--srf-accent-soft)] font-semibold text-[var(--srf-accent)]'
        : 'border-transparent hover:bg-[var(--srf-hover)]'}`}>
      {icon}<span className="flex-1 truncate">{label}</span><span className="rounded-full bg-[var(--srf-chip)] px-2 text-xs">{count ?? '–'}</span>
    </button>
  }
  return <aside className={librarySidebarShellClass}><div className={librarySidebarBodyClass}>
    {groups.map(group => row(group.label, group.count, group.icon, !filters.module && (filters.bindingStatus === 'bound' ? 'all' : filters.bindingStatus ?? 'all') === group.key,
      { bindingStatus: group.key, module: undefined }))}
    <h2 className={libraryNavSectionLabelClass}>业务模块</h2>
    {summary?.modules.map(module => row(module.name, module.count, <FolderOutlined />, filters.module === module.name,
      { module: module.name, bindingStatus: undefined }))}
  </div></aside>
}
