import { Alert, Button, Checkbox, Input, Spin } from 'antd'
import { useState } from 'react'
import type { useUiFunctionCases } from '../hooks/useUiFunctionCases'
import { getErrorMessage } from '@/utils/format'

export function UiFunctionCasePicker({ scope }: { scope: ReturnType<typeof useUiFunctionCases> }) {
  const [search, setSearch] = useState('')
  const { cases, ids, query, toggle } = scope
  if (query.isPending) return <Spin />
  if (query.error) return <Alert type="error" title={getErrorMessage(query.error)}
    action={<Button onClick={() => void query.refetch()}>重新读取功能用例</Button>} />
  if (!cases.length) return <Alert type="info" title="当前需求没有有效的正式功能用例，请先导入功能用例。" />
  const selected = new Set(ids)
  const groups = new Map<string, typeof cases>()
  const visible = cases.filter(item => [item.suiteName, item.module, item.title].join(' ').toLowerCase().includes(search.trim().toLowerCase()))
  for (const item of visible) {
    const group = [item.suiteName, item.module].filter(Boolean).join(' / ') || '未分组'
    if (!groups.has(group)) groups.set(group, [])
    groups.get(group)?.push(item)
  }
  function checkGroup(label: string, items: typeof cases) {
    const count = items.filter(item => selected.has(item.caseId)).length
    return <Checkbox checked={count > 0 && count === items.length} disabled={!items.length}
      indeterminate={count > 0 && count < items.length}
      onChange={event => toggle(items.map(item => item.caseId), event.target.checked)}>{label}</Checkbox>
  }
  return <section aria-label="正式功能用例" className="grid min-w-0 gap-2">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <strong>正式功能用例 · 已选 {ids.length} / {cases.length}</strong>
      {checkGroup(search.trim() ? '全选搜索结果' : '全选', visible)}
    </div>
    <Input allowClear aria-label="搜索功能用例" placeholder="搜索测试集、模块或用例标题" value={search} onChange={event => setSearch(event.target.value)} />
    <div className="max-h-48 overflow-auto rounded-md border border-[var(--app-surface-border)]">
      {!visible.length && <div className="p-2">没有匹配的用例</div>}
      {[...groups].map(([name, items]) => <div key={name}>
        <div className="bg-[var(--app-list-toolbar-bg)] px-3 py-1.5">{checkGroup(name, items)}</div>
        {items.map(item => <div key={item.caseId} className="border-b border-[var(--app-surface-divider)] py-1.5 pr-3 pl-7 last:border-0">
          <Checkbox checked={selected.has(item.caseId)} onChange={event => toggle([item.caseId], event.target.checked)}>{item.title}</Checkbox>
        </div>)}
      </div>)}
    </div>
  </section>
}
