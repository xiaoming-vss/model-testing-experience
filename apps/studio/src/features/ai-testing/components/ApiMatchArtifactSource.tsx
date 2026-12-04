import type { ApiMatchCaseSource, ApiMatchContext, ApiMatchOutputSources, MatchCoverage } from '../api/apiInterfaceMatch.api'
import { matchActionLabels } from '../utils/apiMatchPresentation'
import { MatchGaps } from './ApiMatchGaps'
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

export function ApiMatchCaseSourceList({ rows, labels }: {
  rows: (ApiMatchCaseSource & { caseId?: string })[]
  labels?: Map<string, string>
}) {
  if (!rows.length) return null
  return <details open className={matchDetailClass}>
    <summary>用例与动作来源（{rows.length}）</summary>
    <ol className="m-0 list-decimal pl-5">{[...rows].sort((a, b) => a.caseOrderNo - b.caseOrderNo).map(item =>
      <li key={item.caseId ?? item.caseOrderNo} value={item.caseOrderNo}>
        <strong>{item.name ?? `用例 ${item.caseOrderNo}`}</strong> · 接口 <code>{item.interfaceId}</code> · 记录 v{item.recordVersion}
        {item.caseId ? <div>正式用例 ID <code>{item.caseId}</code></div> : null}
        <div>{item.actionIds.map(id => labels?.get(id) ?? id).join('、')}</div>
      </li>)}</ol>
  </details>
}

export function ApiMatchArtifactSource({ context, generated, designGaps }: {
  context: ApiMatchContext
  generated?: ApiMatchOutputSources
  designGaps?: MatchCoverage[]
}) {
  const labels = matchActionLabels(context.scenarios)
  return <section aria-label="接口匹配来源" className="grid min-w-0 gap-2 border-t border-[var(--app-surface-divider)] py-2 [overflow-wrap:anywhere]">
    <strong>接口匹配来源</strong>
    <div>已确认场景 · {context.scenarios.map(item => item.title).join('、')}</div>
    {context.excludedScenarioIds.length ? <div>本次排除 {context.excludedScenarioIds.length} 个场景</div> : null}
    <MatchGaps gaps={context.coverageGaps} labels={labels} />
    <ApiMatchOutputCoverage gaps={generated?.coverageGaps ?? designGaps ?? []} labels={labels} />
    {generated ? <ApiMatchCaseSourceList rows={generated.cases} labels={labels} /> : null}
  </section>
}
