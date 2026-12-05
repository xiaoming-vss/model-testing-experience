import { Button, Checkbox } from 'antd'
import { useId, useState, Fragment } from 'react'
import type { MatchCandidate, MatchDraftChange } from '../api/apiInterfaceMatch.api'
import { matchErrorLabel } from '../hooks/useApiInterfaceMatch'
import { actionLabel, dependencyLabels, interfaceKey } from '../utils/apiMatchPresentation'
import styles from '../styles/api-match.module.css'
import { ApiMatchAction } from './ApiMatchAction'
import type { MatchInterfacePicker } from './ApiMatchInterfacePicker'
import { MatchGaps } from './ApiMatchGaps'
import { matchHeadingClass, matchListClass, matchToolbarClass } from './apiMatchLayout'

const coverage = {
  missing: { label: '待补齐', tone: 'slate' },
  review: { label: '待复核', tone: 'amber' },
  ready: { label: '可生成', tone: 'green' },
}
type Filter = 'all' | keyof typeof coverage
const filters: Filter[] = ['all', 'missing', 'review', 'ready']

export function ApiMatchScenarios({ draft, eligible, editable, savingDraft, projectId, update, openPicker }: {
  draft: MatchCandidate
  eligible: ReadonlySet<string>
  projectId: string
  editable: boolean
  savingDraft: boolean
  update: (change: MatchDraftChange) => void
  openPicker: (picker: MatchInterfacePicker) => void
}) {
  const [filter, setFilter] = useState<Filter>('all')
  const id = useId()
  const catalog = new Map(draft.catalog.map(item => [interfaceKey(item.interfaceId, item.recordVersion), item]))
  const evidence = new Map(draft.evidence.map(item => [item.evidenceId, item]))
  const matches = new Map(draft.actionMatches.map(item => [item.actionId, item]))
  const labels = new Map(draft.scenarios.flatMap(item => item.actions.map(action => [action.actionId, actionLabel(action)])))
  const invalidated = new Map(draft.invalidations.filter(item => item.actionId).map(item => [item.actionId, item]))
  const reviewToken = draft.coverageToken
  const rows = draft.scenarios.map((scenario, index) => {
    const required = scenario.actions.filter(action => action.required)
    const selected = scenario.actions.filter(action => draft.selections[action.actionId] && !invalidated.has(action.actionId))
    const filled = selected.filter(action => action.required).length
    const missing = required.some(action => !draft.selections[action.actionId]) || !scenario.actions.some(action => draft.selections[action.actionId])
    const status: keyof typeof coverage = eligible.has(scenario.scenarioId) ? 'ready' : missing ? 'missing' : 'review'
    return { scenario, index, required: required.length, selected: selected.length, filled, status }
  })
  const filtered = (value: Filter) => rows.filter(row => value === 'all' || row.status === value)
  const preferred = (items: typeof rows): string | null => {
    const withActions = items.filter(row => row.scenario.actions.length)
    const row = withActions.find(row => row.status === 'missing')
      ?? withActions.find(row => row.status === 'review') ?? withActions[0]
    return row?.scenario.scenarioId ?? null
  }
  const [expanded, setExpanded] = useState(() => preferred(rows))
  const visible = filtered(filter)
  const openId = expanded === null || visible.some(row => row.scenario.scenarioId === expanded)
    ? expanded : preferred(visible)

  return <section data-match-scenario-list className="tp-list-panel min-w-0 rounded-lg border border-app-surface-border" aria-labelledby={`${id}-title`}>
    <div className={`${matchToolbarClass} px-4 pt-4`}>
      <h3 id={`${id}-title`} className={matchHeadingClass}>场景覆盖清单</h3>
      <div className="flex flex-wrap gap-1.5" role="group" aria-label="按覆盖状态筛选">
        {filters.map(value => <Button key={value} size="small" autoInsertSpace={false} type={filter === value ? 'primary' : 'default'}
          aria-pressed={filter === value} onClick={() => {
            if (filter === value) return
            const next = filtered(value)
            setFilter(value)
            setExpanded(next.some(row => row.scenario.scenarioId === openId) ? openId : preferred(next))
          }}>
          {value === 'all' ? '全部' : coverage[value].label}
        </Button>)}
      </div>
    </div>
    <div className="tp-list-body">
      <div className="tp-list-scroll">
        <table className={`${styles.table} w-full border-collapse text-left [overflow-wrap:anywhere] [&_:is(th,td)]:p-2 max-narrow-sm:[&_:is(th,td)]:px-1`}
          aria-labelledby={`${id}-title`}>
          <thead><tr>
            <th scope="col">业务场景</th><th scope="col">必需动作</th><th scope="col">覆盖状态</th>
            <th scope="col" className="text-right"><span className="tp-actions-col-title inline-block w-9 text-center">操作</span></th>
          </tr></thead>
          <tbody>
            {visible.length ? visible.map(({ scenario, index, required, selected, filled, status }) => {
              const { scenarioId } = scenario
              const open = openId === scenarioId
              const reviewed = Boolean(reviewToken && draft.repositoryReviews[scenarioId] === reviewToken)
              const panel = `${id}-${index}`
              const sourceIds = new Set(scenario.actions.flatMap(action => action.sourceBlockIds))
              const material = draft.evidence.filter(item => sourceIds.has(item.sourceBlockId))
              const operation = open ? '收起' : status === 'missing' && editable ? '补齐' : '查看'
              return <Fragment key={scenarioId}>
                <tr className={open ? styles.expanded : undefined}>
                  <th scope="row">{scenario.title}</th>
                  <td className="tabular-nums" aria-label={`已选 ${filled} 个必需动作，共 ${required} 个`}>{filled}/{required}</td>
                  <td><span className={`tp-tone-tag tone-${coverage[status].tone}`}>{coverage[status].label}</span></td>
                  <td className="text-right"><Button size="small" type="link" className={`${styles.toggle} w-9`} aria-label={`${scenario.title} · ${operation}`}
                    aria-expanded={open} aria-controls={panel} onClick={() => setExpanded(open ? null : scenarioId)}>
                    {operation}
                  </Button></td>
                </tr>
                <tr hidden={!open} className={styles.detail}>
                  <td colSpan={4} id={panel}>
                    {open ? <section className="grid gap-2 py-3" aria-label={`${scenario.title}详情`}>
                      <details>
                        <summary className="cursor-pointer">需求材料依据</summary>
                        {material.length ? material.map(item => <figure key={item.evidenceId} className="mx-0 my-2">
                          <blockquote className="m-0">{item.quote}</blockquote>
                          <figcaption className="text-app-surface-text-muted">{item.locator || item.sourceBlockId}</figcaption>
                        </figure>) : <p className="my-2">服务端未返回此场景的材料引文。</p>}
                        {sourceIds.size ? <p className="my-2 text-app-surface-text-muted">材料块 · {[...sourceIds].join('、')}</p> : null}
                      </details>
                      {scenario.dependencies.length ? <details>
                        <summary className="cursor-pointer">跨请求依赖（{scenario.dependencies.length}）</summary>
                        <ul className={matchListClass}>{scenario.dependencies.map((edge, index) => <li key={index}>
                          {labels.get(edge.fromActionId)} → {labels.get(edge.toActionId)} · {dependencyLabels[edge.kind]}
                          {edge.binding?.valueName ? `（${edge.binding.valueName}）` : ''}
                        </li>)}</ul>
                      </details> : null}
                      <MatchGaps gaps={[...scenario.unresolved, ...draft.coverageGaps.filter(gap => gap.scenarioId === scenarioId)]} />
                      {[...scenario.actions].sort((a, b) => a.order - b.order).map(action => {
                        const match = matches.get(action.actionId)
                        const stale = invalidated.get(action.actionId)
                        return match ? <ApiMatchAction key={action.actionId} action={action} match={match} catalog={catalog}
                          projectId={projectId} evidence={evidence} selected={draft.selections[action.actionId]}
                          editable={editable} savingDraft={savingDraft} openPicker={openPicker}
                          stale={stale ? `${matchErrorLabel(stale.reason) ?? '接口选择需复核'}${stale.actualVersion ? ` v${stale.expectedVersion} → v${stale.actualVersion}` : ''}` : undefined}
                          choose={selection => update({ changes: [{ actionId: action.actionId, selection }], repositoryReviews: [] })} /> : null
                      })}
                      {reviewToken ? <Checkbox checked={reviewed} disabled={!editable || (!reviewed && (required !== filled || !selected))}
                        onChange={event => update({ changes: [], repositoryReviews: [
                          { scenarioId, coverageToken: reviewToken, acknowledged: event.target.checked },
                        ] })}>已复核此场景的软件仓库覆盖范围</Checkbox> : null}
                    </section> : null}
                  </td>
                </tr>
              </Fragment>
            }) : <tr><td colSpan={4} className="py-5 text-center text-app-surface-text-muted">没有符合该状态的场景。</td></tr>}
          </tbody>
        </table>
      </div>
    </div>
  </section>
}
