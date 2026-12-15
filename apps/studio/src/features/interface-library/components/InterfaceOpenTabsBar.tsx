import { CloseOutlined, PlusOutlined } from '@ant-design/icons'
import { Tooltip } from 'antd'
import { MethodBadge } from '@/shared/components/MethodBadge'
import type { OpenInterfaceTab } from '../hooks/useOpenInterfaceTabs'

export function InterfaceOpenTabsBar({
  tabs,
  activeId,
  isCreate,
  dirty,
  canWrite,
  onSelect,
  onClose,
  onCreate,
}: {
  tabs: OpenInterfaceTab[]
  activeId?: string
  isCreate: boolean
  dirty: boolean
  canWrite: boolean
  onSelect: (interfaceId: string) => void
  onClose: (interfaceId: string) => void
  onCreate: () => void
}) {
  if (!tabs.length && !isCreate) return null

  return (
    <div
      className="if-open-tabs flex flex-none items-end gap-1 overflow-x-auto border-b border-[var(--srf-card-border)] bg-[var(--srf-card-meta-bg)] px-2.5 pt-1.5 [&>.shared-tab-motion-indicator]:hidden"
      role="tablist"
      aria-label="已打开的接口标签"
    >
      {tabs.map(tab => {
        const active = !isCreate && tab.interfaceId === activeId
        return (
          <div
            key={tab.interfaceId}
            role="tab"
            aria-selected={active}
            tabIndex={0}
            onClick={() => onSelect(tab.interfaceId)}
            onKeyDown={event => {
              if (event.target === event.currentTarget && (event.key === 'Enter' || event.key === ' ')) {
                event.preventDefault()
                onSelect(tab.interfaceId)
              }
            }}
            className={`if-open-tab group inline-flex h-8 max-w-[210px] shrink-0 cursor-pointer items-center gap-1.5 rounded-t-lg border border-b-0 px-2.5 text-xs transition-colors ${
              active
                ? '-mb-px border-[var(--srf-card-border)] bg-[var(--srf-card)] pb-px font-semibold text-[var(--srf-text)]'
                : 'border-transparent bg-transparent text-[var(--srf-text-muted)] hover:bg-[var(--srf-hover)] hover:text-[var(--srf-text)]'
            }`}
            title={`${tab.method} ${tab.path || tab.name}`}
          >
            <MethodBadge method={tab.method} className="shrink-0" />
            <span className="min-w-0 flex-1 truncate">{tab.name}</span>
            {active && dirty ? (
              <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-[var(--app-status-warning-text)]" aria-label="有未保存修改" />
            ) : null}
            {tabs.length > 1 ? (
              <button
                type="button"
                aria-label={`关闭标签 ${tab.name}`}
                onClick={event => {
                  event.stopPropagation()
                  onClose(tab.interfaceId)
                }}
                className="grid h-4 w-4 shrink-0 place-items-center rounded border-0 bg-transparent p-0 text-[10px] text-[var(--srf-text-muted)] opacity-60 transition-opacity hover:bg-[var(--srf-hover)] hover:text-[var(--srf-text)] hover:opacity-100 group-hover:opacity-100"
              >
                <CloseOutlined />
              </button>
            ) : null}
          </div>
        )
      })}
      {isCreate ? (
        <div
          role="tab"
          aria-selected
          className="-mb-px inline-flex h-8 shrink-0 items-center gap-1.5 rounded-t-lg border border-b-0 border-[var(--srf-card-border)] bg-[var(--srf-card)] px-2.5 pb-px text-xs font-semibold text-[var(--srf-text)]"
        >
          <span>新建接口</span>
        </div>
      ) : null}
      {canWrite ? (
        <Tooltip title="新建接口">
          <button
            type="button"
            aria-label="在标签栏新建接口"
            onClick={onCreate}
            className="mb-1 ml-0.5 grid h-6 w-6 shrink-0 place-items-center rounded-md border-0 bg-transparent text-[11px] text-[var(--srf-text-muted)] transition-colors hover:bg-[var(--srf-hover)] hover:text-[var(--srf-text)]"
          >
            <PlusOutlined />
          </button>
        </Tooltip>
      ) : null}
    </div>
  )
}
