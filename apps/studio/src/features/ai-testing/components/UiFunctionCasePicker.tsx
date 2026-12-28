import { SearchOutlined } from '@ant-design/icons'
import { Alert, Button, Checkbox, Input, Spin } from 'antd'
import { useState } from 'react'
import type { useUiFunctionCases } from '../hooks/useUiFunctionCases'
import { getErrorMessage } from '@/utils/format'
import { needsWriteAccess } from '../utils/uiRecorded'

type CaseScope = ReturnType<typeof useUiFunctionCases>

export function UiFunctionCasePicker({ scope }: { scope: CaseScope }) {
  const [search, setSearch] = useState('')
  const [onlySelected, setOnlySelected] = useState(false)
  const { cases, ids, query, toggle } = scope
  if (query.isPending) {
    return (
      <div className="flex flex-1 items-center justify-center p-8">
        <Spin />
      </div>
    )
  }
  if (query.error) {
    return (
      <div className="p-4">
        <Alert
          type="error"
          title={getErrorMessage(query.error)}
          action={<Button onClick={() => void query.refetch()}>重新读取功能用例</Button>}
        />
      </div>
    )
  }
  if (!cases.length) {
    return (
      <div className="p-4">
        <Alert type="info" title="当前需求没有有效的正式功能用例，请先导入功能用例。" />
      </div>
    )
  }

  const selected = new Set(ids)
  const trimmedSearch = search.trim().toLowerCase()
  const visible = cases.filter(item => {
    if (onlySelected && !selected.has(item.caseId)) return false
    if (
      trimmedSearch &&
      ![item.suiteName, item.module, item.title].join(' ').toLowerCase().includes(trimmedSearch)
    ) {
      return false
    }
    return true
  })

  const groups = new Map<string, typeof cases>()
  for (const item of visible) {
    const group = [item.suiteName, item.module].filter(Boolean).join(' / ') || '未分组'
    if (!groups.has(group)) groups.set(group, [])
    groups.get(group)?.push(item)
  }

  return (
    <section aria-label="正式功能用例" className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
      <div className="flex shrink-0 flex-col gap-2.5 border-b border-[var(--app-surface-divider)] bg-[var(--app-list-toolbar-bg)]/60 px-4 py-3">
        <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
          <div className="flex flex-wrap items-baseline gap-2">
            <strong className="text-[var(--app-surface-text)]">正式功能用例</strong>
            <span
              className={`rounded-full border px-2 py-0 font-mono text-[11px] leading-[18px] ${
                ids.length > 0
                  ? 'border-[var(--app-accent-border)] bg-[var(--app-accent-surface)] text-[var(--app-accent)]'
                  : 'border-[var(--app-surface-border)] bg-[var(--app-surface-chip)] text-[var(--app-surface-text-muted)]'
              }`}
            >
              已选 {ids.length} / {cases.length}
            </span>
          </div>
          <div className="flex items-center gap-2 text-[11.5px] text-[var(--app-surface-text-muted)]">
            <button
              type="button"
              onClick={() => setOnlySelected(prev => !prev)}
              className={`cursor-pointer border-0 bg-transparent p-0 transition-colors ${
                onlySelected
                  ? 'font-medium text-[var(--app-accent)]'
                  : 'text-[var(--app-surface-text-muted)] hover:text-[var(--app-surface-text)]'
              }`}
            >
              仅看已选
            </button>
            <span aria-hidden className="text-[var(--app-surface-border)]">
              |
            </span>
            <button
              type="button"
              disabled={!visible.length}
              onClick={() => toggle(visible.map(item => item.caseId), true)}
              className="cursor-pointer border-0 bg-transparent p-0 text-[var(--app-surface-text-muted)] transition-colors hover:text-[var(--app-surface-text)] disabled:cursor-not-allowed disabled:opacity-40"
            >
              {trimmedSearch ? '全选搜索' : '全选'}
            </button>
            <button
              type="button"
              disabled={!ids.length}
              onClick={() => toggle(cases.map(item => item.caseId), false)}
              className="cursor-pointer border-0 bg-transparent p-0 text-[var(--app-surface-text-muted)] transition-colors hover:text-[var(--app-surface-text)] disabled:cursor-not-allowed disabled:opacity-40"
            >
              清空
            </button>
          </div>
        </div>

        <Input
          size="small"
          allowClear
          prefix={<SearchOutlined />}
          aria-label="搜索功能用例"
          placeholder="搜索测试集、模块或用例标题"
          value={search}
          onChange={event => setSearch(event.target.value)}
        />
      </div>

      <div className="min-h-0 flex-1 overflow-auto px-3 py-2.5">
        {!visible.length ? (
          <div className="py-12 text-center text-xs text-[var(--app-surface-text-muted)]">
            没有匹配的用例
          </div>
        ) : (
          <div className="space-y-3">
            {[...groups].map(([name, items]) => (
              <FunctionCaseGroup key={name} name={name} items={items} selected={selected} toggle={toggle} />
            ))}
          </div>
        )}
      </div>
    </section>
  )
}

function FunctionCaseGroup({ name, items, selected, toggle }: {
  name: string
  items: CaseScope['cases']
  selected: Set<string>
  toggle: CaseScope['toggle']
}) {
  const count = items.filter(item => selected.has(item.caseId)).length
  return (
    <div className="space-y-1">
      <div className="flex items-center justify-between gap-2 rounded-[6px] bg-[var(--app-list-toolbar-bg)] px-2.5 py-1.5">
        <Checkbox
          checked={count === items.length}
          indeterminate={count > 0 && count < items.length}
          onChange={event => toggle(items.map(item => item.caseId), event.target.checked)}
        >
          <span className="text-xs font-semibold text-[var(--app-surface-text)]">{name}</span>
        </Checkbox>
        <span className="shrink-0 font-mono text-[11px] tabular-nums text-[var(--app-surface-text-muted)]">
          {count}/{items.length}
        </span>
      </div>
      <div className="pl-2.5">
        {items.map(item => {
          const checked = selected.has(item.caseId)
          return (
            <div
              key={item.caseId}
              className={`flex items-start justify-between gap-2 border-b border-[var(--app-list-row-border)] px-2.5 py-1.5 transition-colors last:border-b-0 ${
                checked ? 'bg-[var(--app-accent-surface)]/75' : 'hover:bg-[var(--app-surface-hover)]'
              }`}
            >
              <Checkbox
                checked={checked}
                onChange={event => toggle([item.caseId], event.target.checked)}
                className="min-w-0 flex-1 text-xs leading-snug"
              >
                <span className={checked ? 'font-medium text-app-surface-text' : 'text-app-surface-text/80'}>
                  {item.title}
                </span>
              </Checkbox>
              {needsWriteAccess(item) ? (
                <span
                  title="包含写操作步骤"
                  className="mt-0.5 shrink-0 rounded border border-[var(--app-surface-border)] bg-[var(--app-surface-chip)] px-1.5 py-0 text-[10px] leading-tight text-[var(--app-surface-text-muted)]"
                >
                  写
                </span>
              ) : null}
            </div>
          )
        })}
      </div>
    </div>
  )
}
