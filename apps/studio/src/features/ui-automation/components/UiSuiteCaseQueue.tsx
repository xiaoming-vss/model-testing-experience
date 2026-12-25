import { PlusOutlined, SearchOutlined, UnorderedListOutlined } from '@ant-design/icons'
import { Button, Empty, Input } from 'antd'
import { useState } from 'react'
import type { UiSuiteItemView } from '../types'

type QueueFilter = 'all' | 'executable' | 'invalidated'

function getStatusDotClass(item: UiSuiteItemView): string {
  if (item.invalidatedAt) return 'bg-[var(--app-status-warning-text)]'
  if (!item.enabled) return 'bg-[var(--srf-text-muted)] opacity-50'
  return 'bg-[var(--app-status-approved-text)]'
}

type RowProps = {
  item: UiSuiteItemView
  index: number
  isSelected: boolean
  disabled: boolean
  isDragging: boolean
  isDropBefore: boolean
  isDropAfter: boolean
  onSelect: () => void
  onDragStart: () => void
  onDragEnd: () => void
  onDragOver: (position: 'before' | 'after') => void
  onDrop: (before: boolean) => void
}

function SuiteQueueRow(props: RowProps) {
  const {
    item, index, isSelected, disabled, isDragging, isDropBefore, isDropAfter,
    onSelect, onDragStart, onDragEnd, onDragOver, onDrop,
  } = props

  return (
    <div
      role="button"
      tabIndex={0}
      aria-current={isSelected ? 'true' : undefined}
      data-suite-item-index={index}
      draggable={!disabled}
      title={[item.caseName, item.module, `${item.stepCount} 步`].filter(Boolean).join(' · ')}
      onClick={onSelect}
      onKeyDown={(event) => {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault()
          onSelect()
        }
      }}
      onDragStart={(event) => {
        const target = event.target as HTMLElement
        if (disabled || ['INPUT', 'BUTTON'].includes(target.tagName)) {
          event.preventDefault()
          return
        }
        onDragStart()
        event.dataTransfer.effectAllowed = 'move'
      }}
      onDragEnd={onDragEnd}
      onDragOver={(event) => {
        event.preventDefault()
        const rect = event.currentTarget.getBoundingClientRect()
        onDragOver(event.clientY < rect.top + rect.height / 2 ? 'before' : 'after')
      }}
      onDrop={(event) => {
        event.preventDefault()
        const rect = event.currentTarget.getBoundingClientRect()
        onDrop(event.clientY < rect.top + rect.height / 2)
      }}
      className={`group relative flex select-none items-center gap-2 rounded-[var(--srf-radius-control)] border px-2.5 py-2 transition-colors ${
        isSelected
          ? 'border-transparent bg-[var(--srf-accent-soft)]'
          : 'border-transparent hover:bg-[var(--srf-hover)]'
      } ${disabled ? 'cursor-pointer' : 'cursor-grab active:cursor-grabbing'} ${
        isDragging ? 'opacity-40' : (!item.enabled || item.invalidatedAt) && !isSelected ? 'opacity-65' : ''
      } ${isDropBefore ? 'border-t-2 border-t-[var(--srf-accent)]' : ''} ${
        isDropAfter ? 'border-b-2 border-b-[var(--srf-accent)]' : ''
      }`}
    >
      <span className={`h-1.5 w-1.5 shrink-0 rounded-full ${getStatusDotClass(item)}`} />
      <span className="w-6 shrink-0 font-mono text-[11px] text-[var(--srf-text-muted)]">
        #{String(index + 1).padStart(2, '0')}
      </span>
      <span
        className={`min-w-0 flex-1 truncate text-[13px] leading-[18px] ${
          isSelected ? 'font-semibold text-[var(--srf-accent-strong)]' : 'font-medium text-[var(--srf-text)]'
        }`}
      >
        {item.caseName}
      </span>
      {item.invalidatedAt ? (
        <span className="shrink-0 rounded-full bg-[var(--app-status-warning-bg)] px-1.5 py-0.5 text-[10px] font-medium leading-3 text-[var(--app-status-warning-text)]">
          已失效
        </span>
      ) : !item.enabled ? (
        <span className="shrink-0 rounded-full bg-[var(--srf-chip)] px-1.5 py-0.5 text-[10px] font-medium leading-3 text-[var(--srf-text-muted)]">
          停用
        </span>
      ) : (
        <span className="shrink-0 font-mono text-[11px] text-[var(--srf-text-muted)]">
          {item.stepCount}步
        </span>
      )}
    </div>
  )
}

type Props = {
  items: UiSuiteItemView[]
  selectedId?: string
  disabled: boolean
  onSelect: (itemId: string) => void
  onReorder: (itemIds: string[]) => void
  onAdd: () => void
}

export function UiSuiteCaseQueue({ items, selectedId, disabled, onSelect, onReorder, onAdd }: Props) {
  const [filter, setFilter] = useState<QueueFilter>('all')
  const [search, setSearch] = useState('')
  const [dragIndex, setDragIndex] = useState<number | null>(null)
  const [dropTarget, setDropTarget] = useState<{ index: number; position: 'before' | 'after' } | null>(null)

  const query = search.trim().toLowerCase()
  const visibleItems = items
    .map((item, index) => ({ item, index }))
    .filter(({ item }) => {
      if (filter === 'executable' && (!item.enabled || Boolean(item.invalidatedAt))) return false
      if (filter === 'invalidated' && !item.invalidatedAt) return false
      if (!query) return true
      return item.caseName.toLowerCase().includes(query) || (item.module ?? '').toLowerCase().includes(query)
    })

  function handleDrop(targetIndex: number, before: boolean) {
    if (dragIndex === null || dragIndex === targetIndex) return
    const ids = items.map((row) => row.itemId)
    const [moved] = ids.splice(dragIndex, 1)
    let toIndex = targetIndex
    if (dragIndex < targetIndex) toIndex -= 1
    if (!before) toIndex += 1
    ids.splice(toIndex, 0, moved)
    onReorder(ids)
    setDragIndex(null)
    setDropTarget(null)
  }

  const executableCount = items.filter((item) => item.enabled && !item.invalidatedAt).length
  const invalidatedCount = items.filter((item) => Boolean(item.invalidatedAt)).length

  return (
    <section
      aria-label="引用用例"
      className="flex min-h-0 min-w-0 flex-col overflow-hidden rounded-[var(--srf-radius-card)] border border-[var(--srf-card-border)] bg-[var(--srf-card)] max-[1180.01px]:max-h-[460px]"
    >
      <div className="flex flex-none items-center justify-between gap-2 border-b border-[var(--srf-divider)] px-3 py-2.5">
        <span className="inline-flex items-center gap-1.5 text-[12px] font-bold leading-[18px] text-[var(--srf-text)]">
          <UnorderedListOutlined className="text-[13px] text-[var(--srf-accent)]" aria-hidden />
          引用用例
          <span className="rounded-full bg-[var(--srf-count-badge)] px-1.5 font-mono text-[11px] font-medium leading-[18px] text-[var(--srf-accent-strong)]">
            {items.length}
          </span>
        </span>
        <Button
          type="text"
          size="small"
          icon={<PlusOutlined />}
          disabled={disabled}
          aria-label="引用用例"
          title="从 UI 用例库引用用例"
          onClick={onAdd}
        />
      </div>

      <div className="flex-none border-b border-[var(--srf-divider)] px-3 py-2.5">
        <Input
          allowClear
          value={search}
          prefix={<SearchOutlined />}
          placeholder="搜索用例名或模块"
          onChange={(e) => setSearch(e.target.value)}
        />
        <div className="mt-2 flex flex-wrap items-center gap-1 text-[11px] text-[var(--srf-text-secondary)]">
          <span>状态:</span>
          {([
            ['all', '全部', items.length],
            ['executable', '可执行', executableCount],
            ['invalidated', '失效', invalidatedCount],
          ] as const).map(([value, label, count]) => (
            <button
              key={value}
              type="button"
              className={`tp-chip px-1.5 text-[11px]${filter === value ? ' active' : ''}`}
              aria-pressed={filter === value}
              onClick={() => setFilter(value)}
            >
              {label}
              <span className="ml-0.5 font-mono text-[10px] opacity-70" aria-hidden="true">{count}</span>
            </button>
          ))}
        </div>
      </div>

      <div className="min-h-0 flex-1 overflow-auto p-2">
        {items.length === 0 ? (
          <div className="p-4">
            <Empty description="暂未引用 UI 用例">
              <Button size="small" icon={<PlusOutlined />} disabled={disabled} onClick={onAdd}>从 UI 用例库勾选引用</Button>
            </Empty>
          </div>
        ) : visibleItems.length === 0 ? (
          <div className="p-6 text-center text-xs text-[var(--srf-text-muted)]">没有匹配的引用用例</div>
        ) : (
          <div className="flex flex-col gap-0.5">
            {visibleItems.map(({ item, index }) => (
              <SuiteQueueRow
                key={item.itemId}
                item={item}
                index={index}
                isSelected={item.itemId === selectedId}
                disabled={disabled}
                isDragging={dragIndex === index}
                isDropBefore={dropTarget?.index === index && dropTarget.position === 'before'}
                isDropAfter={dropTarget?.index === index && dropTarget.position === 'after'}
                onSelect={() => onSelect(item.itemId)}
                onDragStart={() => setDragIndex(index)}
                onDragEnd={() => { setDragIndex(null); setDropTarget(null) }}
                onDragOver={(position) => { if (dragIndex !== null && dragIndex !== index) setDropTarget({ index, position }) }}
                onDrop={(before) => handleDrop(index, before)}
              />
            ))}
          </div>
        )}
      </div>

      <div className="flex flex-none items-center justify-between border-t border-[var(--srf-divider)] px-3 py-2 text-[11px] text-[var(--srf-text-muted)]">
        <span>共 {visibleItems.length} 条</span>
        <span>{disabled ? '只读' : '拖拽可排序'}</span>
      </div>
    </section>
  )
}
