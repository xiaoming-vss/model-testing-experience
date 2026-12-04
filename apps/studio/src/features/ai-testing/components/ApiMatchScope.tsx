import { Alert, Button, Checkbox } from 'antd'
import { useState } from 'react'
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
  const actions = new Set(included.flatMap(scenario => scenario.actions
    .filter(action => draft.selections[action.actionId]).map(action => action.actionId)))
  const missingDependencies = draft.scenarios.flatMap(scenario => scenario.dependencies).some(
    edge => actions.has(edge.toActionId) && !actions.has(edge.fromActionId),
  )
  const interfaceCount = new Set([...actions].map(id => draft.selections[id]?.interfaceId)).size
  const ready = included.length > 0 && included.every(item => eligible.has(item.scenarioId)) && !missingDependencies

  return <section aria-label="生成范围" className="grid min-w-0 gap-2 border-t border-[var(--app-surface-divider)] pt-3 [overflow-wrap:anywhere]">
    <h3 className="m-0 font-semibold">生成范围</h3>
    <div role="status">{eligible.size}/{draft.scenarios.length} 个场景可生成 · 已选 {included.length} 个场景、{interfaceCount} 个去重接口</div>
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
    {missingDependencies ? <Alert type="warning" title="所选范围缺少依赖动作，请包含依赖场景或调整选择。" /> : null}
    {draft.coverageGaps.some(gap => selectedIds.has(gap.scenarioId)) || included.some(item => item.dependencies.length)
      ? <Alert type="info" title="生成单请求用例，跨请求顺序、状态和传值依赖作为覆盖缺口保留。" /> : null}
    <div><Button type="primary" disabled={disabled || !ready} onClick={() => onConfirm({
      scenarioIds: included.map(item => item.scenarioId),
      acknowledgeExcludedScenarioIds: excluded.map(item => item.scenarioId),
    })}>确认并提取配置</Button></div>
  </section>
}
