import type { ApiMatchContext, ApiMatchOutputSources, MatchCoverage } from '../api/apiInterfaceMatch.api'
import { MatchGaps } from './ApiMatchScenarios'
import { matchListClass, matchDetailClass } from './apiMatchLayout'

export function ApiMatchOutputCoverage({ gaps, labels }: { gaps: MatchCoverage[]; labels?: Map<string, string> }) {
  if (!gaps.length) return null
  return <details className={matchDetailClass}>
    <summary>设计覆盖缺口（{gaps.length}）</summary>
    <ul className={matchListClass}>{gaps.map(gap =>
      <li key={`${gap.interfaceKey}:${gap.actionId}:${gap.constraintId ?? gap.code}`}>
        {labels?.get(gap.actionId) ?? gap.actionId} · {gap.constraintId ? `未覆盖约束 ${gap.constraintId}` : '未覆盖动作'}
      </li>)}</ul>
  </details>
}

export function ApiMatchArtifactSource({ context, generated, designGaps }: {
  context: ApiMatchContext
  generated?: ApiMatchOutputSources
  designGaps?: MatchCoverage[]
}) {
  const labels = new Map(context.scenarios.flatMap(item => item.actions.map(action => [
    action.actionId, `${item.title} · ${action.verb}${action.object}`,
  ])))
  return <section aria-label="接口匹配来源" className="grid min-w-0 gap-2 border-t border-[var(--app-surface-divider)] py-2 [overflow-wrap:anywhere]">
    <strong>接口匹配来源</strong>
    <div>已确认场景 · {context.scenarios.map(item => item.title).join('、')}</div>
    {context.excludedScenarioIds.length ? <div>本次排除 {context.excludedScenarioIds.length} 个场景</div> : null}
    <MatchGaps gaps={context.coverageGaps} />
    <ApiMatchOutputCoverage gaps={generated?.coverageGaps ?? designGaps ?? []} labels={labels} />
    {generated?.cases.length ? <details>
      <summary>用例与动作来源（{generated.cases.length}）</summary>
      <ul className={matchListClass}>{generated.cases.map(item => <li key={item.caseOrderNo}>
        {item.name} · 记录 v{item.recordVersion} · {item.actionIds.map(id => labels.get(id) ?? id).join('、')}
      </li>)}</ul>
    </details> : null}
  </section>
}
