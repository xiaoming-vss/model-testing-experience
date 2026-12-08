import { Alert, Button, Tag } from 'antd'
import type { InterfaceConfigItem } from '../api/interfaceConfig.api'

type SelectionRowsProps = {
  items: InterfaceConfigItem[]
  canRemove?: boolean
  onRemove?: (interfaceId: string) => void
  highlightId?: string
}

function interfaceLabel(item: InterfaceConfigItem) {
  return [item.method, item.fullPath || item.path || item.interfaceId].filter(Boolean).join(' ')
}

/** Compact rows shared by the read-only fallback and the unassigned-interface disclosure. */
export function InterfaceConfigSelectionRows({ items, canRemove = false, onRemove, highlightId }: SelectionRowsProps) {
  return <ul className="m-0 list-none divide-y divide-(--srf-card-border) p-0">
    {items.map(item => <li key={item.interfaceId} data-highlight={highlightId === item.interfaceId || undefined}
      style={highlightId === item.interfaceId ? { background: 'var(--srf-accent-soft)' } : undefined}
      className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1 py-2">
      <div className="min-w-0 grow">
        <div className="flex flex-wrap items-center gap-x-1 gap-y-0.5">
          <strong className="text-xs font-medium [overflow-wrap:anywhere]">{item.name || '不可用接口'}</strong>
          {highlightId === item.interfaceId && <Tag className="m-0" color="blue">已补回</Tag>}
          <Tag className="m-0">{item.source === 'manual' ? '手动添加' : '自动匹配'}</Tag>
          <Tag className="m-0" color={item.availability === 'available' ? 'success' : 'warning'}>
            {item.availability === 'available' ? '可用' : '已不可用'}
          </Tag>
        </div>
        <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-xs text-(--srf-text-secondary)">
          <code className="[overflow-wrap:anywhere]">{interfaceLabel(item)}</code>
          <span className="[overflow-wrap:anywhere]">{item.softwareRepositoryName || '未关联仓库'}</span>
        </div>
        {item.availability === 'unavailable' && <p className="m-0 mt-1 text-xs text-(--app-status-warning-text)">
          接口定义已不可用；采用预检会阻止继续采用。
        </p>}
      </div>
      {canRemove && onRemove && <Button type="link" size="small" danger className="shrink-0 px-0"
        aria-label={`从配置移除接口 ${item.name || item.interfaceId}`}
        onClick={() => onRemove(item.interfaceId)}>从配置移除接口</Button>}
    </li>)}
  </ul>
}

/** Read-only complete selection for versions saved without a dependency graph. */
export function InterfaceConfigSelectionReadOnly({ items }: { items: InterfaceConfigItem[] }) {
  return <section aria-label="接口选集（只读）" className="min-w-0 space-y-2">
    <div className="flex flex-wrap items-center gap-x-2">
      <h3 className="m-0 text-sm font-semibold leading-6">接口选集</h3>
      <Tag className="m-0">{items.length} 个接口</Tag>
      <Tag className="m-0">只读</Tag>
    </div>
    <Alert type="info" showIcon title="该版本没有依赖图"
      description="接口选择可以逐项核对，但不能编辑依赖图，也不提供从配置移除。可基于此版本继续生成。" />
    {items.length
      ? <div className="rounded-lg border border-(--srf-card-border) bg-(--srf-card) px-3">
        <InterfaceConfigSelectionRows items={items} />
      </div>
      : <p className="m-0 rounded-lg border border-dashed border-(--srf-card-border) px-3 py-6 text-center text-xs text-(--srf-text-secondary)">
        当前没有可查看的接口。
      </p>}
  </section>
}
