import { DownOutlined, RightOutlined } from '@ant-design/icons'
import { Button, Checkbox, Tag } from 'antd'
import { useQuery } from '@tanstack/react-query'
import { useId, useMemo, useState, type ReactNode } from 'react'
import { interfaceLibraryApi } from '@/features/interface-library/api/interfaceLibrary.api'
import type {
  MatchAction, MatchActionResult, MatchAssessment, MatchCandidate, MatchCatalogEntry,
  MatchDraftChange, MatchEvidence, MatchSelection,
} from '../api/apiInterfaceMatch.api'
import { matchErrorLabel } from '../hooks/useApiInterfaceMatch'
import type { MatchInterfacePicker } from './ApiMatchInterfacePicker'
import { MatchGaps } from './ApiMatchGaps'
import { matchActionsClass, matchListClass } from './apiMatchLayout'

const statuses = {
  clear: '明确匹配', needs_choice: '待选择', unmatched: '未匹配', search_incomplete: '检索不完整',
}
const fits = { direct: '直接引用', semantic: '语义匹配', possible: '可能匹配', conflict: '依据冲突' }
const origins = { preselected: '预选', candidate: '候选选择', manual_supplement: '人工补选' }
const dependencyKinds = { sequence: '顺序', state: '状态', data: '传值' }
const actionLabel = (action: MatchAction) => `${action.order}. ${action.verb}${action.object}`
const interfaceKey = (id: string, version: number) => `${id}:${version}`

function ScenarioPanel({ title, defaultOpen, children }: { title: string; defaultOpen: boolean; children: ReactNode }) {
  const [open, setOpen] = useState(defaultOpen)
  const panel = useId()
  return <section className="min-w-0 border-b border-[var(--app-surface-divider)]">
    <h3 className="m-0 text-sm"><button type="button" aria-expanded={open} aria-controls={panel}
      className="flex w-full cursor-pointer items-center gap-2 rounded-md border-0 bg-transparent px-2 py-2 text-left text-inherit hover:bg-app-surface-hover [overflow-wrap:anywhere]"
      onClick={() => setOpen(value => !value)}>
      {open ? <DownOutlined aria-hidden /> : <RightOutlined aria-hidden />}
      <span className="min-w-0">{title}</span>
    </button></h3>
    <div id={panel} hidden={!open} className="px-2 pb-2">{open ? children : null}</div>
  </section>
}

function AssessmentItem({ assessment, entry, evidence, chosen, editable, onPick, onPreview }: {
  assessment: MatchAssessment
  entry: MatchCatalogEntry
  evidence: Map<string, MatchEvidence>
  chosen: boolean
  editable: boolean
  onPick: () => void
  onPreview: () => void
}) {
  return <li className="grid min-w-0 gap-2 border-t border-[var(--app-surface-divider)] py-2 [overflow-wrap:anywhere]">
    <div>
      <strong>{entry.name}</strong> <Tag>{fits[assessment.fit]}</Tag>
      <div><code>{entry.method} {entry.fullPath}</code></div>
      <div>{entry.softwareRepositoryName} · 记录 v{entry.recordVersion}{entry.sourceVersion ? ` · 来源 ${entry.sourceVersion}` : ''}</div>
    </div>
    <details>
      <summary>匹配依据与字段差异</summary>
      {entry.description ? <p>{entry.description}</p> : null}
      {assessment.evidenceIds.map(id => {
        const item = evidence.get(id)
        return item ? <figure key={id}>
          <blockquote className="m-0">{item.quote}</blockquote>
          <figcaption>{item.locator || item.sourceBlockId}</figcaption>
        </figure> : null
      })}
      <ul className={matchListClass}>
        {assessment.differences.map(({ dimension, fieldPath, note }, index) =>
          <li key={`${dimension}:${index}`}>{fieldPath || dimension} · {note}</li>)}
        <li>请求字段 · {[...entry.requestSummary.query, ...entry.requestSummary.fields].join('、') || '无'}</li>
        <li>响应 {entry.responseSummary.status} · {entry.responseSummary.fields.join('、') || '无字段'}</li>
      </ul>
    </details>
    <div className={matchActionsClass}>
      <Button size="small" onClick={onPreview}>查看接口定义</Button>
      {editable ? <Button size="small" disabled={chosen || !entry.generatable} onClick={onPick}>
        {chosen ? '已选' : entry.generatable ? '选用此接口' : '暂不支持生成'}
      </Button> : null}
    </div>
  </li>
}

function ActionRow({ action, match, selected, catalog, evidence, editable, stale, projectId, choose, openPicker }: {
  action: MatchAction
  match: MatchActionResult
  selected?: MatchSelection | null
  catalog: Map<string, MatchCatalogEntry>
  evidence: Map<string, MatchEvidence>
  editable: boolean
  stale?: string
  projectId: string
  choose: (selection: MatchSelection | null) => void
  openPicker: (picker: MatchInterfacePicker) => void
}) {
  const entry = selected ? catalog.get(interfaceKey(selected.interfaceId, selected.recordVersion)) : undefined
  const detail = useQuery({
    queryKey: ['apiMatchInterfaceDefinition', projectId, selected?.interfaceId],
    queryFn: () => interfaceLibraryApi.getApiInterface(selected!.interfaceId),
    enabled: Boolean(selected && !entry && !stale),
    retry: false,
  })
  const live = !stale && !detail.isError && detail.data?.version === selected?.recordVersion ? detail.data : undefined
  const definition = entry ?? live
  const picker = { action, match, selected }
  return <section className="grid min-w-0 gap-2 border-t border-[var(--app-surface-divider)] py-3 [overflow-wrap:anywhere]" aria-label={actionLabel(action)}>
    <div>
      <strong>{actionLabel(action)}</strong> <Tag>{action.required ? '必需' : '可选'}</Tag>
      <Tag>{statuses[match.matchStatus]}</Tag>
      {selected ? <Tag>{stale ? '选择已失效' : origins[selected.origin]}</Tag> : null}
    </div>
    {action.stateTransition ? <div>状态变化 · {action.stateTransition.from || '未指定'} → {action.stateTransition.to || '未指定'}</div> : null}
    {action.preconditions.map(rule => <div key={rule.constraintId}>前置 · {rule.text}{rule.basisStatus === 'needs_confirmation' ? '（待确认）' : ''}</div>)}
    <MatchGaps gaps={match.unresolved} />
    {selected ? <div>
      已选 {definition ? `${definition.name} · ${definition.method} ${definition.fullPath ?? ''} · ${definition.softwareRepositoryName}` : selected.interfaceId} · 记录 v{selected.recordVersion}
      {!entry || stale ? <Button size="small" type="link" onClick={() => openPicker({ ...picker, previewId: selected.interfaceId })}>查看当前定义</Button> : null}
    </div> : null}
    {stale ? <div>{stale}</div> : null}
    {match.assessments.length ? <ul className="m-0 list-none p-0">
      {match.assessments.map(assessment => {
        const { interfaceId, recordVersion } = assessment.candidateRef
        const key = interfaceKey(interfaceId, recordVersion)
        const item = catalog.get(key)
        return item ? <AssessmentItem key={key} assessment={assessment} entry={item} evidence={evidence}
          chosen={selected?.interfaceId === interfaceId && selected.recordVersion === recordVersion}
          editable={editable} onPreview={() => openPicker({ ...picker, previewId: interfaceId, previewVersion: recordVersion })}
          onPick={() => choose({ interfaceId, recordVersion, definitionDigest: item.definitionDigest, origin: 'candidate' })} /> : null
      })}
    </ul> : <div>{match.matchStatus === 'search_incomplete' ? '检索不完整，未返回候选接口。' : '暂无候选接口'}</div>}
    {editable ? <div className={matchActionsClass}>
      <Button size="small" onClick={() => openPicker(picker)}>从接口库补选</Button>
      {selected ? <Button size="small" onClick={() => choose(null)}>取消选择</Button> : null}
    </div> : null}
  </section>
}

export function ApiMatchScenarios({ draft, editable, projectId, update, openPicker }: {
  draft: MatchCandidate
  projectId: string
  editable: boolean
  update: (change: MatchDraftChange) => void
  openPicker: (picker: MatchInterfacePicker) => void
}) {
  const catalog = useMemo(() => new Map(draft.catalog.map(item => [interfaceKey(item.interfaceId, item.recordVersion), item])), [draft.catalog])
  const evidence = useMemo(() => new Map(draft.evidence.map(item => [item.evidenceId, item])), [draft.evidence])
  const matchByAction = new Map(draft.actionMatches.map(item => [item.actionId, item]))
  const labels = new Map(draft.scenarios.flatMap(item => item.actions.map(action => [action.actionId, actionLabel(action)])))
  const invalidated = new Map(draft.invalidations.filter(item => item.actionId).map(item => [item.actionId, item]))
  const selected = (action: MatchAction) => Boolean(draft.selections[action.actionId] && !invalidated.has(action.actionId))
  const reviewToken = draft.coverageToken
  return <div>{draft.scenarios.map((scenario, index) => {
      const required = scenario.actions.filter(item => item.required)
      const filled = required.filter(selected).length
      const reviewed = Boolean(reviewToken && draft.repositoryReviews[scenario.scenarioId] === reviewToken)
      return <ScenarioPanel key={scenario.scenarioId} defaultOpen={index === 0}
        title={`${scenario.title} · 必需动作已选 ${filled}/${required.length}`}>
          {scenario.dependencies.length ? <ul className="m-0 pl-5 [overflow-wrap:anywhere]" aria-label="跨请求依赖">
            {scenario.dependencies.map((edge, index) => <li key={index}>
              {labels.get(edge.fromActionId)} → {labels.get(edge.toActionId)} · {dependencyKinds[edge.kind]}
              {edge.binding?.valueName ? `（${edge.binding.valueName}）` : ''}
            </li>)}
          </ul> : null}
          <MatchGaps gaps={[...scenario.unresolved, ...draft.coverageGaps.filter(gap => gap.scenarioId === scenario.scenarioId)]} />
          {[...scenario.actions].sort((a, b) => a.order - b.order).map(action => {
            const match = matchByAction.get(action.actionId)
            const stale = invalidated.get(action.actionId)
            return match ? <ActionRow key={action.actionId} action={action} match={match} catalog={catalog} projectId={projectId} evidence={evidence}
              selected={draft.selections[action.actionId]} editable={editable} openPicker={openPicker}
              stale={stale ? `${matchErrorLabel(stale.reason) ?? '接口选择需复核'}${stale.actualVersion ? ` v${stale.expectedVersion} → v${stale.actualVersion}` : ''}` : undefined}
              choose={selection => update({ changes: [{ actionId: action.actionId, selection }], repositoryReviews: [] })} /> : null
          })}
          {reviewToken ? <Checkbox checked={reviewed}
            disabled={!editable || (!reviewed && (required.length !== filled || !scenario.actions.some(selected)))}
            onChange={event => update({ changes: [], repositoryReviews: [
              { scenarioId: scenario.scenarioId, coverageToken: reviewToken, acknowledged: event.target.checked },
            ] })}>已复核此场景的软件仓库覆盖范围</Checkbox> : null}
      </ScenarioPanel>
    })}</div>
}
