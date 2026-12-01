import { Tag } from 'antd'

import { UiSurfaceHarvest } from './UiSurfaceHarvest'
import { uisvChecklistRowClass } from './uiStageVisualClasses'
import type { Checklist, Item } from './uiElementChecklist'

const statuses = {
  reuse: { label: '复用', color: 'success' },
  new: { label: '新增候选', color: 'processing' },
  repair: { label: '修订候选', color: 'warning' },
  unresolved: { label: '未解决', color: 'error' },
}

export function UiElementChecklist({ checklist }: { checklist: Checklist }) {
  const groups = new Map<string, Item[]>()
  for (const item of checklist.items) {
    const key = JSON.stringify([item.route, item.state])
    const group = groups.get(key)
    if (group) group.push(item)
    else groups.set(key, [item])
  }
  return <section aria-label="待审核元素清单" className="grid min-w-0 gap-4">
    <div className={uisvChecklistRowClass} aria-label="清单汇总">
      {Object.entries(statuses).map(([status, meta]) => <Tag key={status} color={meta.color}>
        {meta.label} {checklist.items.filter(item => item.status === status).length
          + (status === 'unresolved' ? checklist.gaps.length : 0)}
      </Tag>)}
    </div>
    {[...groups].map(([key, items]) => <section key={key} className="min-w-0 rounded-lg border border-[var(--app-surface-divider)]">
      <header className="flex flex-wrap items-baseline gap-2 border-b border-[var(--app-surface-divider)] p-3">
        <h3 className="m-0 text-sm font-semibold">{items[0].state}</h3><code>{items[0].route}</code>
      </header>
      <ul className="m-0 list-none divide-y divide-[var(--app-surface-divider)] p-0">
        {items.map(item => {
          const meta = statuses[item.status]
          const locator = item.locator ?? (item.status === 'reuse' ? item.libraryElement : undefined)
          return <li key={JSON.stringify([item.scope, item.name])} className="grid min-w-0 gap-2 p-3">
            <div className={uisvChecklistRowClass}><strong>{item.name}</strong><Tag color={meta.color}>{meta.label}</Tag></div>
            <div>{item.scope} · {item.reason}</div>
            {locator ? <code className="rounded bg-[var(--app-surface-hover)] p-2 [overflow-wrap:anywhere]">
              {locator.locatorType} · {locator.locatorValue}
            </code> : null}
            {item.parameters?.length ? <div>定位参数 {item.parameters.map(param => param.name).join('、')}</div> : null}
            {item.evidence ? <div>现场命中 {item.evidence.matches} 个 · {item.evidence.tag}{item.evidence.label ? ` · ${item.evidence.label}` : ''}</div> : null}
            {item.libraryElement ? <div className="[overflow-wrap:anywhere]">
              元素库 {item.libraryElement.elementId} · v{item.libraryElement.version}
              {item.oldEvidence ? <> · 旧定位命中 {item.oldEvidence.matches} 个 <code>{item.libraryElement.locatorValue}</code></> : null}
            </div> : null}
            <div className="text-[var(--app-surface-text-muted)] [overflow-wrap:anywhere]">
              材料 {item.materialRefs.join('、')}{item.sourceRef ? <> · 源码 <code>{item.sourceRef}</code></> : null}
            </div>
          </li>
        })}
      </ul>
    </section>)}
    {Array.isArray(checklist.harvest) && checklist.harvest.length > 0
      ? <UiSurfaceHarvest harvest={checklist.harvest} />
      : null}
    {checklist.gaps.length > 0 ? <section>
      <h3 className="text-sm font-semibold">未确定页面或状态的缺口</h3>
      <ul className="space-y-1 pl-5">{checklist.gaps.map((gap, index) => <li key={index}>{gap}</li>)}</ul>
    </section> : null}
  </section>
}
