import { RightOutlined, SearchOutlined } from '@ant-design/icons'
import { Button, Input } from 'antd'
import { useId, useState, type Ref } from 'react'
import type { ApiConfigCaseView, ApiConfigDiagramData } from '../../utils/apiConfigDiagram'
import { apiCaseScenario, apiCaseScenarios, type ApiCandidateGroup } from '../../utils/apiCandidateReview'
import { METHOD_BASE, methodTone } from './apiConfigClasses'
import styles from '../../styles/api-config.module.css'

const FOCUS_RING = 'focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-[var(--app-review-focus-ring)]'
const RAIL_STATUS_TEXT = 'm-0 text-[12px] text-[var(--ai-text-secondary)]'

export function ApiCandidateRail({ data, groups, selected, needsSelection, reading, listRef, onSelect }: {
  data: ApiConfigDiagramData
  groups: ApiCandidateGroup[]
  selected?: ApiConfigCaseView
  needsSelection: boolean
  reading: boolean
  listRef: Ref<HTMLElement>
  onSelect: (key: string) => void
}) {
  const id = useId()
  const [query, setQuery] = useState('')
  const [scenario, setScenario] = useState('')
  const [expanded, setExpanded] = useState<Map<string, boolean>>(() => new Map())
  const [closedMatches, setClosedMatches] = useState<Set<string>>(new Set())
  const term = query.trim().toLowerCase()
  const filtered = Boolean(term || scenario)
  const results = groups.map((group, index) => ({ group, index, cases: group.cases.filter((apiCase) => {
    const text = `${apiCase.method} ${apiCase.path} ${apiCase.name} ${group.path}`.toLowerCase()
    return (!scenario || apiCaseScenario(apiCase.name) === scenario) && text.includes(term)
  }) })).filter((entry) => entry.cases.length)
  const matches = results.reduce((total, entry) => total + entry.cases.length, 0)
  const selectionFiltered = selected && !results.some((entry) => entry.cases.includes(selected))
  const interfaceCount = groups.filter((group) => group.linked).length

  function toggle(key: string, open: boolean) {
    if (!filtered) {
      setExpanded((current) => new Map(current).set(key, !open))
      return
    }
    setClosedMatches((current) => {
      const next = new Set(current)
      if (next.has(key)) next.delete(key)
      else next.add(key)
      return next
    })
  }

  function clearFilters() {
    setQuery('')
    setScenario('')
    setClosedMatches(new Set())
    document.getElementById(`${id}-search`)?.focus()
  }

  return <aside aria-label="接口与用例" className={`flex min-h-0 min-w-0 flex-col border-r border-[var(--app-list-row-border)] bg-[var(--app-shell-sidebar)] @max-[48rem]:border-r-0${reading ? ' @max-[48rem]:hidden' : ''}`}>
    <div className="grid shrink-0 gap-2 border-b border-[var(--app-list-row-border)] p-4">
      <div>
        <h2 className="tp-list-title">接口与用例</h2>
        <p className={RAIL_STATUS_TEXT}><b>{interfaceCount}</b> 个接口 · <b>{data.cases.length}</b> 条用例</p>
      </div>
      <Input id={`${id}-search`} aria-label="搜索用例名称、路径或方法" className="min-w-0" allowClear
        prefix={<SearchOutlined aria-hidden />} placeholder="搜索名称、路径或方法" value={query}
        onChange={(event) => { setQuery(event.target.value); setClosedMatches(new Set()) }} />
      <label className="flex items-center justify-between gap-2 text-[12px] text-[var(--ai-text-secondary)]">
        场景类型
        <select value={scenario} onChange={(event) => { setScenario(event.target.value); setClosedMatches(new Set()) }}
          className={`rounded-[var(--srf-radius-control)] border border-[var(--app-surface-border)] bg-[var(--app-surface)] px-2 py-1 text-[var(--ai-text)] ${FOCUS_RING}`}>
          <option value="">全部</option>
          {apiCaseScenarios.map((type) => <option key={type}>{type}</option>)}
        </select>
      </label>
      {needsSelection ? <p role="status" className={RAIL_STATUS_TEXT}>
        产物已更新，无法确认原用例，请重新选择。
      </p> : null}
    </div>

    <nav ref={listRef} aria-label="接口分组及用例" className="min-h-0 flex-1 overflow-y-auto px-3 py-1">
      {!matches ? <div className="grid justify-items-start gap-2 p-2 text-[12px] text-[var(--ai-text-secondary)]">
        <strong>{filtered ? '没有匹配的用例' : '暂无候选用例'}</strong>
        {filtered ? <Button size="small" onClick={clearFilters}>清除筛选</Button> : null}
      </div> : results.map(({ group, index, cases }) => {
        const open = filtered ? !closedMatches.has(group.key)
          : expanded.get(group.key) ?? (index === 0 || group.cases.some((apiCase) => apiCase === selected))
        const groupId = `${id}-group-${index}`
        return <div key={group.key} className="border-b border-[var(--app-list-row-border)] py-1">
          <button type="button" aria-expanded={open} aria-controls={groupId} onClick={() => toggle(group.key, open)}
            className={`grid w-full cursor-pointer grid-cols-[minmax(0,1fr)_auto] gap-x-2 rounded-[var(--srf-radius-control)] border-0 bg-transparent px-2 py-2 text-left hover:bg-[var(--srf-hover)] ${FOCUS_RING}`}>
            <span className="inline-flex min-w-0 items-center gap-2">
              <RightOutlined aria-hidden className={`${styles.chevron}${open ? ` ${styles.chevronOpen}` : ''} text-[10px] text-[var(--ai-text-secondary)]`} />
              <span className={`${METHOD_BASE} ${methodTone(group.method)}`}>{group.method}</span>
              {!group.linked ? <span className="text-[11px] text-[var(--ai-text-secondary)]">未识别接口</span> : null}
            </span>
            <span className="whitespace-nowrap text-[12px] text-[var(--ai-text-secondary)]">{filtered ? `${cases.length}/${group.cases.length}` : group.cases.length} 条</span>
            {group.path === '-' ? null : <code className="col-span-2 ml-4 text-[11px] text-[var(--ai-text-secondary)] [overflow-wrap:anywhere]">{group.path}</code>}
          </button>
          <div id={groupId} hidden={!open} className="ml-2 border-l border-[var(--app-list-row-border)] pl-2">
            {cases.map((apiCase) => <button type="button" key={apiCase.key} data-api-case-key={apiCase.key} aria-current={selected?.key === apiCase.key}
              title={apiCase.name} onClick={() => {
                if (filtered) setExpanded((current) => new Map(current).set(group.key, true))
                onSelect(apiCase.key)
              }}
              className={`block w-full cursor-pointer rounded-[var(--srf-radius-control)] border-0 bg-transparent px-2 py-2 text-left text-[12px] leading-5 [overflow-wrap:anywhere] hover:bg-[var(--srf-hover)] aria-[current=true]:bg-[var(--srf-accent-soft)] aria-[current=true]:font-semibold aria-[current=true]:text-[var(--srf-accent-strong)] ${FOCUS_RING}`}>
              {apiCase.orderNo ? <span aria-hidden className="mr-1.5 font-mono text-[11px] text-[var(--ai-text-secondary)]">#{apiCase.orderNo}</span> : null}
              {apiCase.name}
              {apiCase.path !== group.path ? <code className="block text-[11px]">{apiCase.path}</code> : null}
            </button>)}
          </div>
        </div>
      })}
    </nav>
    {selected ? <div className="shrink-0 border-t border-[var(--app-list-row-border)] px-4 py-2 text-[12px] text-[var(--ai-text-secondary)]">
      <p className="m-0 min-w-0 [overflow-wrap:anywhere]" role="status">
        {filtered ? `匹配 ${results.filter(({ group }) => group.linked).length} 个接口 · ${matches} 条用例` : `当前用例 ${selected.orderNo ? `#${selected.orderNo}` : selected.name}`}
        {selectionFiltered ? ` · 保留当前用例 ${selected.orderNo ? `#${selected.orderNo}` : selected.name}` : ''}
      </p>
      {selectionFiltered && matches ? <Button type="link" size="small" onClick={clearFilters}>清除筛选</Button> : null}
      <Button size="small" type="link" className="hidden @max-[48rem]:inline-flex" onClick={() => onSelect(selected.key)}>查看当前用例</Button>
    </div> : null}
    {data.cases.length ? <details className="shrink-0 border-t border-[var(--app-list-row-border)] px-4 py-2 text-[12px] text-[var(--ai-text-secondary)]">
      <summary className={`cursor-pointer ${FOCUS_RING}`}>产物概览</summary>
      <dl className="m-0 mt-2 grid grid-cols-[1fr_auto] gap-x-3 gap-y-1">
        <dt>含认证头的用例</dt><dd className="m-0">{data.authHeaderCount}</dd>
        <dt>提取规则</dt><dd className="m-0">{data.totalExtractRules}</dd>
        <dt>断言规则</dt><dd className="m-0">{data.totalAssertRules}</dd>
      </dl>
    </details> : null}
  </aside>
}
