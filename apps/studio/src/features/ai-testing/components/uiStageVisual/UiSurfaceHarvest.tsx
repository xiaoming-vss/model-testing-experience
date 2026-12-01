import { Tag } from 'antd'

import type { HarvestState } from './uiElementChecklist'
import { uisvChecklistRowClass } from './uiStageVisualClasses'

export function UiSurfaceHarvest({ harvest }: { harvest: HarvestState[] }) {
  return <section aria-label="本次现场盘点" className="grid min-w-0 gap-3">
    <h3 className="m-0 text-sm font-semibold">本次现场盘点</h3>
    {harvest.map((state) => {
      const controls = state.controls ?? []
      return <details key={JSON.stringify([state.route, state.state, state.stateMarker])}
        className="min-w-0 rounded-lg border border-[var(--app-surface-divider)]">
        <summary className="flex cursor-pointer flex-wrap items-center gap-2 p-3">
          <strong>{state.state}</strong><code>{state.route}</code>
          <Tag color={state.reached ? 'success' : 'error'}>{state.reached ? '已到达' : '未到达'}</Tag>
          {state.scope ? <Tag>{state.scope === 'dialog' ? '弹窗' : '页面'}</Tag> : null}
          <span className="text-[var(--app-surface-text-muted)]">{controls.length} 个控件</span>
          {state.truncated ? <Tag color="warning">已截断</Tag> : null}
          {state.durationMs ? <span className="text-[var(--app-surface-text-muted)]">
            {(state.durationMs / 1000).toFixed(1)} 秒
          </span> : null}
        </summary>
        {state.reason ? <p className="m-0 px-3 pb-3">{state.reason}</p> : null}
        {controls.length > 0 ? <ul className="m-0 list-none divide-y divide-[var(--app-surface-divider)] border-t border-[var(--app-surface-divider)] p-0">
          {controls.map((control, index) => <li key={`${index}-${control.tag}-${control.label ?? ''}`} className="grid min-w-0 gap-1 p-3">
            <div className={uisvChecklistRowClass}>
              <strong>{control.label || '(无标签)'}</strong>
              <Tag>{control.tag}</Tag>
              <span className="text-[var(--app-surface-text-muted)]">{control.scope === 'dialog' ? '弹窗内' : '页面'}</span>
              {(control.targetNames ?? []).map(name => <Tag key={name} color="processing">需求：{name}</Tag>)}
            </div>
            {control.locator ? <code className="rounded bg-[var(--app-surface-hover)] p-2 [overflow-wrap:anywhere]">
              {control.locator.locatorType} · {control.locator.locatorValue}
            </code> : <div className="text-[var(--app-surface-text-muted)]">无可复用定位属性</div>}
            {control.evidence ? <div>
              现场命中 {control.evidence.matches} 个{control.evidence.label ? ` · ${control.evidence.label}` : ''}
            </div> : null}
          </li>)}
        </ul> : null}
      </details>
    })}
  </section>
}
