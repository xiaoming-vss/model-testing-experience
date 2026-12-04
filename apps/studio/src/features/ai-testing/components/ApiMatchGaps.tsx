import type { MatchGap } from '../api/apiInterfaceMatch.api'
import { gapLabels } from '../utils/apiMatchPresentation'
import { matchDetailClass, matchListClass } from './apiMatchLayout'

export function MatchGaps({ gaps, labels }: { gaps: MatchGap[]; labels?: Map<string, string> }) {
  if (!gaps.length) return null
  return <details className={matchDetailClass}>
    <summary>覆盖缺口（{gaps.length}）</summary>
    <ul className={matchListClass}>{gaps.map((gap, index) => <li key={`${gap.code}:${index}`}>
      {gapLabels[gap.code] ? `${gapLabels[gap.code]} · ` : ''}
      {gap.actionId && labels?.has(gap.actionId) ? `${labels.get(gap.actionId)} · ` : ''}
      {gap.detail}
    </li>)}</ul>
  </details>
}
