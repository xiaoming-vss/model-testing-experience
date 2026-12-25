import { DownOutlined, RightOutlined } from '@ant-design/icons'
import { Alert, Button, Checkbox, Input } from 'antd'
import { useState, type ReactNode } from 'react'
import { libraryToolbarGroupClass } from '@/shared/utils/libraryClasses'
import { statCardLabelClass } from '@/shared/utils/surfaceClasses'
import { cx } from '@/shared/utils/cx'
import { changeKinds, changeLabels, changeTone, type ChangeKind } from '../utils/functionChanges'
import { toDisplayText } from '../utils/functionalOutput'
import type { GeneratedCaseEntry, GeneratedCasesModel } from '../utils/generatedCasesModel'
import { ChangeFilter } from './FunctionChangeReview'

export type FunctionImportSelection = {
  model: GeneratedCasesModel
  selectedFunctionKeys: string[]
  onChange: (keys: string[]) => void
}

type Selection = {
  selected: ReadonlySet<string>
  toggle: (entries: GeneratedCaseEntry[], checked: boolean) => void
}

function CaseGroup({ title, level, entries, selected, toggle, children }: Selection & {
  title: string
  level: '模块' | '用例类型'
  entries: GeneratedCaseEntry[]
  children: ReactNode
}) {
  const [collapsed, setCollapsed] = useState(false)
  const available = entries.filter(entry => !entry.imported)
  const count = available.filter(entry => selected.has(entry.importKey)).length
  const label = (collapsed ? '展开' : '收起') + title
  return <div>
    <div className={cx('flex items-center gap-2 px-2 py-1.5', level === '模块' ? 'bg-app-surface-hover' : 'pl-6')}>
      <Button type="text" size="small" title={label} aria-label={label} aria-expanded={!collapsed}
        icon={collapsed ? <RightOutlined /> : <DownOutlined />} onClick={() => setCollapsed(!collapsed)} />
      <Checkbox aria-label={level + '：' + title} disabled={!available.length}
        checked={count > 0 && count === available.length} indeterminate={count > 0 && count < available.length}
        onChange={event => toggle(available, event.target.checked)}>
        <span className="font-semibold [overflow-wrap:anywhere]">{title}</span>
      </Checkbox>
      <span className="ml-auto shrink-0 text-xs tabular-nums text-app-surface-text-muted">已选 {count} / {available.length}</span>
    </div>
    {!collapsed && children}
  </div>
}

function CaseRow({ entry, selected, toggle }: Selection & { entry: GeneratedCaseEntry }) {
  const { changeType, finding, imported, importKey, testCase } = entry
  const priority = toDisplayText(testCase.raw.priority)
  const consequence = finding && (changeType === 'invalidate'
    ? `标记原用例 #${finding.original.caseId} 失效` : `${changeLabels[changeType]}原用例 #${finding.original.caseId}`)
  return <div className="border-t border-app-surface-border py-2 pr-3 pl-14 hover:bg-app-surface-hover">
    <Checkbox aria-label={'用例：' + testCase.displayName} disabled={imported} checked={selected.has(importKey)}
      onChange={event => toggle([entry], event.target.checked)}>
      <span className={cx('flex flex-wrap items-center gap-2 [overflow-wrap:anywhere]', imported && 'text-app-surface-text-muted')}>
        <span className={cx('rounded px-1.5 text-xs', changeTone[changeType])}>{changeLabels[changeType]}</span>
        <span>{testCase.displayName}</span>
        {priority && <span className="rounded border border-app-surface-border px-1 text-xs">{/^\d+$/.test(priority) ? 'P' + priority : priority}</span>}
        {imported && <span className="rounded bg-app-surface-hover px-1.5 text-xs">{entry.status}</span>}
      </span>
      {consequence && <span className="block break-all text-xs text-app-surface-text-muted">{consequence}</span>}
    </Checkbox>
  </div>
}

export function FunctionImportSelectionTree({ model, selectedFunctionKeys, onChange }: FunctionImportSelection) {
  const [search, setSearch] = useState('')
  const [filter, setFilter] = useState<ChangeKind | 'all'>('all')
  const query = search.trim().toLowerCase()
  const matches = (entry: GeneratedCaseEntry) => (filter === 'all' || entry.changeType === filter)
    && (!query || entry.moduleName.toLowerCase().includes(query) || entry.testCase.displayName.toLowerCase().includes(query))
  const selected = new Set(selectedFunctionKeys)
  const pending = model.entries.filter(entry => !entry.imported)
  const visiblePending = pending.filter(matches)
  const checked = pending.filter(entry => selected.has(entry.importKey))
  const remaining = pending.length - checked.length
  const uncheckedHistory = pending.filter(entry =>
    (entry.changeType === 'modify' || entry.changeType === 'invalidate') && !selected.has(entry.importKey))
  const breakdown = changeKinds.map(kind =>
    changeLabels[kind] + ' ' + checked.filter(entry => entry.changeType === kind).length).join(' · ')
  function toggle(entries: GeneratedCaseEntry[], value: boolean) {
    const next = new Set(selected)
    for (const entry of entries) {
      if (value) next.add(entry.importKey)
      else next.delete(entry.importKey)
    }
    onChange([...next])
  }
  const selection = { selected, toggle }
  return <section aria-label="选择导入用例" className="grid min-w-0 gap-2 text-app-surface-text">
    <div className="flex flex-wrap items-center justify-between gap-1" aria-live="polite">
      <strong>本次已选 {checked.length} 条 · 待导入 {pending.length} 条 · 已导入 {model.entries.length - pending.length} 条</strong>
      <span className={statCardLabelClass}>{breakdown}</span>
    </div>
    {uncheckedHistory.length > 0 && <Alert type="info" showIcon
      title={`有 ${uncheckedHistory.length} 条历史用例修改/建议失效默认未勾选，请核对后按需勾选导入`} />}
    <div className={libraryToolbarGroupClass}>
      <Input className="min-w-44 flex-1" size="small" allowClear placeholder="搜索模块或用例标题"
        aria-label="搜索模块或用例标题" value={search} onChange={event => setSearch(event.target.value)} />
      <ChangeFilter entries={model.entries} filter={filter} select={setFilter} />
      <Button size="small" disabled={visiblePending.every(entry => selected.has(entry.importKey))}
        onClick={() => toggle(visiblePending, true)}>全选当前</Button>
      <Button size="small" disabled={!checked.length} onClick={() => onChange([])}>清空</Button>
    </div>
    <div className="max-h-[320px] overflow-y-auto rounded-lg border border-app-surface-border bg-app-surface">
      {!model.entries.some(matches) && <div className="p-6 text-center text-app-surface-text-muted">没有匹配的用例</div>}
      {model.modules.map(module => {
        const entries = module.entries.filter(matches)
        if (!entries.length) return null
        return <CaseGroup key={module.id} level="模块" title={module.title} entries={entries} {...selection}>
          {module.scenes.map(scene => {
            const cases = scene.cases.filter(matches)
            if (!cases.length) return null
            return <CaseGroup key={scene.id} level="用例类型" title={scene.title} entries={cases} {...selection}>
              {cases.map(entry => <CaseRow key={entry.importKey} entry={entry} {...selection} />)}
            </CaseGroup>
          })}
        </CaseGroup>
      })}
    </div>
    {remaining > 0 && <span className={statCardLabelClass}>其余 {remaining} 条暂不导入，后续可随时继续分批导入</span>}
  </section>
}
