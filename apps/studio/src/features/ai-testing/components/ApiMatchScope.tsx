import { Alert, Button, Checkbox } from 'antd'
import { useState } from 'react'
import { matchErrorLabel } from '../hooks/useApiInterfaceMatch'
import { dependencyLabels, describeMatchScope, matchActionLabels } from '../utils/apiMatchPresentation'
import { MatchGaps } from './ApiMatchGaps'
import { matchListClass } from './apiMatchLayout'
import type { MatchCandidate, MatchConfirmScope } from '../api/apiInterfaceMatch.api'

export function ApiMatchScope({ draft, disabled, onConfirm }: {
  draft: MatchCandidate
  disabled: boolean
  onConfirm: (scope: MatchConfirmScope) => void
}) {
  const [subset, setSubset] = useState(false)
  const [chosen, setChosen] = useState<string[]>([])
  const eligible = new Set(draft.eligibleScenarioIds)
  const included = draft.scenarios.filter(scenario => !subset || chosen.includes(scenario.scenarioId))
  const selectedIds = new Set(included.map(scenario => scenario.scenarioId))
  const excluded = draft.scenarios.filter(scenario => !selectedIds.has(scenario.scenarioId))
  const summary = describeMatchScope(draft, included)
  const labels = matchActionLabels(draft.scenarios)
  const entries = new Map(draft.catalog.map(item => [`${item.interfaceId}:${item.recordVersion}`, item]))
  const ready = included.length > 0 && summary.validScenarios.length === included.length && !summary.unclosed

  return <section aria-label="生成范围" className="grid min-w-0 gap-2 border-t border-[var(--app-surface-divider)] pt-3 [overflow-wrap:anywhere]">
    <h3 className="m-0 font-semibold">生成范围</h3>
    <div role="status">{eligible.size}/{draft.scenarios.length} 个场景可生成 · 已选 {summary.validScenarios.length} 个有效场景、{summary.interfaces.length} 个去重接口</div>
    {!eligible.size ? <p className="m-0">补齐必需动作和依赖，并完成所需的软件仓库复核后可生成。</p> : null}
    <Checkbox checked={subset} disabled={disabled || (!subset && !eligible.size)} onChange={event => {
      setSubset(event.target.checked)
      setChosen([])
    }}>仅生成所选独立场景</Checkbox>
    {subset ? <ul className="m-0 grid list-none gap-1 p-0">
      {draft.scenarios.map(scenario => <li key={scenario.scenarioId}>
        <Checkbox checked={chosen.includes(scenario.scenarioId)}
          disabled={disabled || (!eligible.has(scenario.scenarioId) && !chosen.includes(scenario.scenarioId))}
          onChange={event => setChosen(previous => event.target.checked
            ? [...previous, scenario.scenarioId] : previous.filter(id => id !== scenario.scenarioId))}>
          {scenario.title}{eligible.has(scenario.scenarioId) ? '' : '（待补齐或复核）'}
        </Checkbox>
      </li>)}
    </ul> : !ready ? <p className="m-0">待补齐或复核 · {included.filter(item => !eligible.has(item.scenarioId)).map(item => item.title).join('、')}</p> : null}
    {excluded.length ? <p className="m-0">本次排除 · {excluded.map(item => item.title).join('、')}</p> : null}
    {summary.interfaces.length ? <details open>
      <summary>实际选入的接口与动作</summary>
      <ul className={matchListClass}>{summary.interfaces.map(item => {
        const entry = entries.get(`${item.interfaceId}:${item.version}`)
        return <li key={item.interfaceId}>
          <strong>{entry ? `${entry.method} ${entry.fullPath} · ${entry.softwareRepositoryName}` : item.interfaceId}</strong> · 记录 v{item.version}
          <ul className={matchListClass}>{item.actionIds.map(id => <li key={id}>{labels.get(id)}</li>)}</ul>
        </li>
      })}</ul>
    </details> : null}
    {summary.invalid.size ? <details open>
      <summary>待复核的接口选择</summary>
      <ul className={matchListClass}>{[...summary.invalid].map(([id, item]) => <li key={id}>
        {id && labels.get(id)} · {matchErrorLabel(item.reason) ?? '接口选择需复核'}
        {item.actualVersion ? ` v${item.expectedVersion} → v${item.actualVersion}` : ''}
      </li>)}</ul>
    </details> : null}
    {summary.unclosed ? <Alert type="warning" title="所选范围缺少依赖动作，请包含依赖场景或调整选择。" /> : null}
    <MatchGaps gaps={draft.coverageGaps.filter(gap => selectedIds.has(gap.scenarioId))} labels={labels} />
    {summary.dependencies.length ? <details open>
      <summary>单请求用例的跨请求缺口</summary>
      <ul className={matchListClass}>{summary.dependencies.map((edge, index) => <li key={index}>
        {dependencyLabels[edge.kind]} · {labels.get(edge.fromActionId)} → {labels.get(edge.toActionId)}
        {edge.binding?.valueName ? `（${edge.binding.valueName}）` : ''}
      </li>)}</ul>
    </details> : null}
    <div><Button type="primary" disabled={disabled || !ready} onClick={() => onConfirm({
      scenarioIds: included.map(item => item.scenarioId),
      acknowledgeExcludedScenarioIds: excluded.map(item => item.scenarioId),
    })}>确认并提取配置</Button></div>
  </section>
}
