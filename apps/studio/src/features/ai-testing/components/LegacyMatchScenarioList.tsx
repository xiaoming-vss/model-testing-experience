import { Alert } from 'antd'
import type { MatchCandidate, MatchEvidence, MatchGap } from '../api/apiInterfaceMatch.api'
import { legacyMatchErrorLabel } from '../hooks/useLegacyMatchHistory'
import { actionLabel, dependencyLabels, interfaceKey } from '../utils/apiMatchPresentation'
import { MatchGaps } from './ApiMatchGaps'
import { matchActionsClass, matchDetailClass, matchHeadingClass, matchListClass, matchPlainListClass, matchToolbarClass } from './apiMatchLayout'

const originLabels = {
  preselected: '预选',
  candidate: '候选选择',
  manual_supplement: '人工补选',
}

const matchStatusLabels = {
  clear: '明确匹配',
  needs_choice: '待选择',
  unmatched: '未匹配',
  search_incomplete: '检索不完整',
}

const fitLabels = {
  direct: '直接匹配',
  semantic: '语义匹配',
  possible: '可能匹配',
  conflict: '存在冲突',
}

function EvidenceList({ items, title }: { items: MatchEvidence[]; title: string }) {
  if (!items.length) return null
  return (
    <details className={matchDetailClass}>
      <summary>{title}（{items.length}）</summary>
      <ul className={matchListClass}>
        {items.map(item => (
          <li key={item.evidenceId}>
            {item.locator ? <span className="font-mono text-(--srf-accent)">{item.locator} · </span> : null}
            <span>{item.quote}</span>
          </li>
        ))}
      </ul>
    </details>
  )
}

export function LegacyMatchScenarioList({ candidate }: { candidate: MatchCandidate }) {
  const catalog = new Map(candidate.catalog.map(item => [interfaceKey(item.interfaceId, item.recordVersion), item]))
  const labels = new Map(candidate.scenarios.flatMap(s => s.actions.map(a => [a.actionId, actionLabel(a)])))
  const invalidated = new Map(candidate.invalidations.filter(item => item.actionId).map(item => [item.actionId, item]))
  const actionMatchMap = new Map(candidate.actionMatches.map(item => [item.actionId, item]))
  const evidenceById = new Map(candidate.evidence.map(item => [item.evidenceId, item]))
  const scenarioIds = new Set(candidate.scenarios.map(item => item.scenarioId))
  const orphanGaps = candidate.coverageGaps.filter(gap => !scenarioIds.has(gap.scenarioId))
  const usedEvidenceIds = new Set<string>()

  if (!candidate.scenarios.length && !orphanGaps.length && !candidate.evidence.length) {
    return <Alert type="info" showIcon title="该历史匹配记录没有可展示的场景明细。" />
  }

  return (
    <section aria-label="历史场景只读明细" className="grid min-w-0 gap-2">
      <h3 className={matchHeadingClass}>历史场景与已选接口（只读）</h3>
      {candidate.scenarios.length ? (
        <ul className={`${matchPlainListClass} grid gap-2`}>
          {candidate.scenarios.map(scenario => {
            const requiredCount = scenario.actions.filter(action => action.required).length
            const selectedCount = scenario.actions.filter(action => candidate.selections[action.actionId]).length
            const actionGaps: MatchGap[] = scenario.actions.flatMap(action => actionMatchMap.get(action.actionId)?.unresolved ?? [])
            const gaps = [...scenario.unresolved, ...actionGaps, ...candidate.coverageGaps.filter(gap => gap.scenarioId === scenario.scenarioId)]
            const blockIds = new Set(scenario.actions.flatMap(action => action.sourceBlockIds))
            const scenarioEvidence = candidate.evidence.filter(ev => blockIds.has(ev.sourceBlockId))
            scenarioEvidence.forEach(ev => usedEvidenceIds.add(ev.evidenceId))
            return (
              <li key={scenario.scenarioId} className="grid min-w-0 gap-2 rounded-lg border border-(--app-surface-border) bg-(--srf-card) p-3">
                <div className={matchToolbarClass}>
                  <strong>{scenario.title}</strong>
                  <span className="text-xs text-(--srf-text-secondary) tabular-nums">
                    已选 {selectedCount}/{scenario.actions.length} 个动作（必需 {requiredCount} 个）
                  </span>
                </div>
                <ul className={`${matchPlainListClass} grid gap-1.5`}>
                  {[...scenario.actions].sort((a, b) => a.order - b.order).map(action => {
                    const selection = candidate.selections[action.actionId]
                    const entry = selection ? catalog.get(interfaceKey(selection.interfaceId, selection.recordVersion)) : undefined
                    const stale = invalidated.get(action.actionId)
                    const actionMatch = actionMatchMap.get(action.actionId)
                    return (
                      <li key={action.actionId} className="border-t border-(--app-list-row-border) pt-1.5 text-xs">
                        <div className={matchActionsClass}>
                          <span className="font-medium text-(--srf-text)">{actionLabel(action)}</span>
                          <span className="tp-tone-tag tone-slate">{action.required ? '必需' : '可选'}</span>
                          {actionMatch ? (
                            <span className={`tp-tone-tag tone-${actionMatch.matchStatus === 'clear' ? 'green' : 'amber'}`}>
                              {matchStatusLabels[actionMatch.matchStatus]}
                            </span>
                          ) : null}
                          {selection ? (
                            <span className={`tp-tone-tag tone-${stale ? 'amber' : 'slate'}`}>
                              {stale ? '选择已漂移' : originLabels[selection.origin]}
                            </span>
                          ) : (
                            <span className="text-(--srf-text-muted)">未选择接口</span>
                          )}
                        </div>
                        {selection ? (
                          <div className="mt-0.5 text-(--srf-text-secondary)">
                            <span>{entry?.name || selection.interfaceId}</span>
                            {entry ? <> · <code>{entry.method} {entry.fullPath}</code></> : null}
                            {' · '}记录 v{selection.recordVersion}
                          </div>
                        ) : null}
                        {stale ? (
                          <div className="mt-0.5 text-(--app-status-warning-text)">
                            {legacyMatchErrorLabel(stale.reason) ?? '接口选择需复核'}
                            {stale.actualVersion ? ` v${stale.expectedVersion} → v${stale.actualVersion}` : ''}
                          </div>
                        ) : null}
                        {actionMatch?.assessments.length ? (
                          <details className={matchDetailClass}>
                            <summary>动作评估（{actionMatch.assessments.length}）</summary>
                            <ul className={matchListClass}>
                              {actionMatch.assessments.map((assessment, idx) => {
                                const ref = catalog.get(interfaceKey(assessment.candidateRef.interfaceId, assessment.candidateRef.recordVersion))
                                const evs = assessment.evidenceIds.map(id => evidenceById.get(id)).filter((v): v is MatchEvidence => Boolean(v))
                                evs.forEach(ev => usedEvidenceIds.add(ev.evidenceId))
                                return (
                                  <li key={`${assessment.candidateRef.interfaceId}:${assessment.candidateRef.recordVersion}:${idx}`}>
                                    <span>{ref?.name || assessment.candidateRef.interfaceId}</span>
                                    {ref ? <> · <code>{ref.method} {ref.fullPath}</code></> : null}
                                    {' · '}{fitLabels[assessment.fit]}
                                    {assessment.differences.map((diff, diffIdx) => (
                                      <div key={diffIdx} className="text-(--srf-text-secondary)">
                                        {diff.fieldPath ? `${diff.fieldPath}：` : ''}{diff.note}
                                      </div>
                                    ))}
                                    {evs.map(ev => (
                                      <div key={ev.evidenceId} className="text-(--srf-text-secondary)">
                                        {ev.locator ? `${ev.locator}：` : ''}{ev.quote}
                                      </div>
                                    ))}
                                  </li>
                                )
                              })}
                            </ul>
                          </details>
                        ) : null}
                      </li>
                    )
                  })}
                </ul>
                <EvidenceList items={scenarioEvidence} title="冻结材料摘引" />
                {scenario.dependencies.length ? (
                  <details className="text-xs">
                    <summary className="cursor-pointer">跨请求依赖（{scenario.dependencies.length}）</summary>
                    <ul className={matchListClass}>
                      {scenario.dependencies.map((edge, index) => (
                        <li key={index}>
                          {labels.get(edge.fromActionId) ?? edge.fromActionId} → {labels.get(edge.toActionId) ?? edge.toActionId} · {dependencyLabels[edge.kind]}
                          {edge.binding?.valueName ? `（${edge.binding.valueName}）` : ''}
                        </li>
                      ))}
                    </ul>
                  </details>
                ) : null}
                <MatchGaps gaps={gaps} labels={labels} />
              </li>
            )
          })}
        </ul>
      ) : null}
      <EvidenceList items={candidate.evidence.filter(ev => !usedEvidenceIds.has(ev.evidenceId))} title="其他冻结摘引" />
      <MatchGaps gaps={orphanGaps} labels={labels} />
    </section>
  )
}
