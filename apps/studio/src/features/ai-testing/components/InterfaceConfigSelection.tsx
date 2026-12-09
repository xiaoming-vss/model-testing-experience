import { DeleteOutlined, PlusOutlined } from '@ant-design/icons'
import { Alert, Button, Tag } from 'antd'
import { useEffect, useRef } from 'react'
import { MethodBadge } from '@/shared/components/MethodBadge'
import type { InterfaceConfigItem } from '../api/interfaceConfig.api'
import styles from '../styles/interface-config-workspace.module.css'

type SelectionRowsProps = {
  items: InterfaceConfigItem[]
  canRemove?: boolean
  onRemove?: (interfaceId: string) => void
  highlightId?: string
  restoredId?: string
  onJoin?: (id: string) => void
  referenced?: ReadonlySet<string>
  compact?: boolean
}

function interfaceLabel(item: InterfaceConfigItem) {
  return [item.method, item.fullPath || item.path || item.interfaceId].filter(Boolean).join(' ')
}

export const interfacePoolDragType = 'application/x-mtx-interface-config'

export function InterfaceConfigSelectionRows({ items, canRemove = false, onRemove, highlightId, restoredId, onJoin, referenced, compact }: SelectionRowsProps) {
  const highlight = useRef<HTMLLIElement>(null)
  const highlighted = items.find(item => item.interfaceId === (highlightId ?? restoredId))?.interfaceId
  useEffect(() => { highlight.current?.scrollIntoView?.({ block: 'nearest' }) }, [highlighted])
  return <ul className="m-0 list-none divide-y divide-(--srf-card-border) p-0">
    {items.map(item => {
      const assigned = referenced?.has(item.interfaceId)
      const draggable = Boolean(onJoin && !assigned && item.availability === 'available')
      const marked = item.interfaceId === highlighted
      const name = item.name || item.interfaceId
      return <li key={item.interfaceId} ref={marked ? highlight : undefined}
      className={`flex min-w-0 items-start gap-1 py-2 ${marked ? 'bg-(--srf-accent-soft)' : ''}`}
      draggable={draggable} onDragStart={draggable ? event => {
        event.dataTransfer.effectAllowed = 'copy'
        event.dataTransfer.setData(interfacePoolDragType, item.interfaceId)
      } : undefined}>
      <div className="min-w-0 grow">
        <div className="flex flex-wrap items-center gap-x-1 gap-y-0.5">
          {compact && item.method && <MethodBadge method={item.method} className={styles.methodBadge} />}
          <strong className="text-xs font-medium [overflow-wrap:anywhere]">{item.name || '不可用接口'}</strong>
        </div>
        <div className="my-1 flex min-w-0 flex-wrap items-center gap-x-2 text-xs text-(--srf-text-secondary)">
          <code className={compact ? 'block min-w-0 max-w-full truncate' : '[overflow-wrap:anywhere]'}
            title={compact ? interfaceLabel(item) : undefined}>{compact ? item.path || item.fullPath || item.interfaceId : interfaceLabel(item)}</code>
          <span className="[overflow-wrap:anywhere]">{item.softwareRepositoryName || '未关联仓库'}</span>
        </div>
        <div className="flex flex-wrap items-center gap-x-1.5 gap-y-0.5">
          {restoredId === item.interfaceId && <Tag className="m-0" color="blue">已补回</Tag>}
          <Tag className="m-0">{item.source === 'manual' ? '手动添加' : '自动匹配'}</Tag>
          {(!compact || item.availability !== 'available') && <Tag className="m-0" color={item.availability === 'available' ? 'success' : 'warning'}>
            {item.availability === 'available' ? '可用' : '已不可用'}
          </Tag>}
          {assigned && <Tag className="m-0">本场景已编入</Tag>}
        </div>
        {item.availability === 'unavailable' && <p className="m-0 mt-1 text-xs text-(--app-status-warning-text)">
          接口定义已不可用；采用预检会阻止继续采用。
        </p>}
      </div>
      <div className="flex shrink-0 items-center">
        {onJoin && <Button type="text" size="small" icon={<PlusOutlined />} disabled={!draggable} aria-label={`加入当前场景 ${name}`}
          title={assigned ? '本场景已编入，可从接口库显式添加重复步骤' : '加入当前场景'} onClick={() => onJoin(item.interfaceId)} />}
        {canRemove && onRemove && <Button type="text" size="small" danger icon={<DeleteOutlined />} title="从配置移除接口"
          aria-label={`从配置移除接口 ${name}`} onClick={() => onRemove(item.interfaceId)} />}
      </div>
    </li>})}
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
