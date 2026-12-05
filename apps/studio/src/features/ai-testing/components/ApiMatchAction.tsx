import { Button, Tag } from 'antd'
import { useQuery } from '@tanstack/react-query'
import { interfaceLibraryApi } from '@/features/interface-library/api/interfaceLibrary.api'
import type {
  MatchAction, MatchActionResult, MatchAssessment, MatchCatalogEntry, MatchEvidence, MatchSelection,
} from '../api/apiInterfaceMatch.api'
import type { MatchInterfacePicker } from './ApiMatchInterfacePicker'
import { MatchGaps } from './ApiMatchGaps'
import { actionLabel, interfaceKey } from '../utils/apiMatchPresentation'
import { matchActionsClass, matchListClass, matchPlainListClass } from './apiMatchLayout'

const statuses = {
  clear: '明确匹配', needs_choice: '待选择', unmatched: '查无匹配', search_incomplete: '检索不完整',
}
const fits = { direct: '直接引用', semantic: '语义匹配', possible: '可能匹配', conflict: '依据冲突' }
const origins = { preselected: '预选', candidate: '候选选择', manual_supplement: '人工补选' }

function AssessmentItem({ assessment, entry, evidence, chosen, editable, savingDraft, onPick, onPreview }: {
  assessment: MatchAssessment
  entry: MatchCatalogEntry
  evidence: Map<string, MatchEvidence>
  chosen: boolean
  editable: boolean
  savingDraft: boolean
  onPick: () => void
  onPreview: () => void
}) {
  return <li className="grid min-w-0 gap-2 border-t border-[var(--app-surface-divider)] py-2 [overflow-wrap:anywhere]">
    <div>
      <strong>{entry.name}</strong> <Tag>{fits[assessment.fit]}</Tag>
      <div><code>{entry.method} {entry.fullPath}</code></div>
      <div className="text-app-surface-text-muted">{entry.softwareRepositoryName || '仓库名称未返回'} · 记录 v{entry.recordVersion}{entry.sourceVersion ? ` · 来源 ${entry.sourceVersion}` : ''}</div>
    </div>
    <details>
      <summary className="cursor-pointer">匹配依据与字段差异</summary>
      {entry.description ? <p>{entry.description}</p> : null}
      {!assessment.evidenceIds.some(id => evidence.has(id)) ? <p>服务端未返回此候选的材料引文。</p> : null}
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
      {editable || savingDraft ? <Button size="small" disabled={!editable || chosen || !entry.generatable} onClick={onPick}>
        {chosen ? '已选' : entry.generatable ? '选用此接口' : '暂不支持生成'}
      </Button> : null}
    </div>
  </li>
}

export function ApiMatchAction({ action, match, selected, catalog, evidence, editable, savingDraft, stale, projectId, choose, openPicker }: {
  action: MatchAction
  match: MatchActionResult
  selected?: MatchSelection | null
  catalog: Map<string, MatchCatalogEntry>
  evidence: Map<string, MatchEvidence>
  editable: boolean
  savingDraft: boolean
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
  const path = entry?.fullPath ?? live?.fullPath ?? live?.path
  const candidates = match.assessments.length
  const picker = { action, match, selected }
  return <section className="grid min-w-0 gap-2 border-t border-[var(--app-surface-divider)] py-3 [overflow-wrap:anywhere]" aria-label={actionLabel(action)}>
    <div className={`${matchActionsClass} items-center`}>
      <strong>{actionLabel(action)}</strong>
      <span className="tp-tone-tag tone-slate">{action.required ? '必需' : '可选'}</span>
      {match.matchStatus === 'search_incomplete' || !selected
        ? <Tag>{match.matchStatus === 'search_incomplete' ? '检索不完整' : candidates ? '已有候选待选' : statuses[match.matchStatus]}</Tag>
        : null}
      {selected ? <Tag>{stale ? '选择已失效' : origins[selected.origin]}</Tag> : null}
    </div>
    {action.stateTransition ? <div>状态变化 · {action.stateTransition.from || '未指定'} → {action.stateTransition.to || '未指定'}</div> : null}
    {action.preconditions.map(rule => <div key={rule.constraintId}>前置 · {rule.text}{rule.basisStatus === 'needs_confirmation' ? '（待确认）' : ''}</div>)}
    <MatchGaps gaps={match.unresolved} />
    {selected ? <div>
      <strong>已选 {definition?.name || selected.interfaceId}</strong>
      <div className="text-app-surface-text-muted">
        {definition ? <><code>{definition.method} {path}</code> · {definition.softwareRepositoryName || '仓库名称未返回'} · </> : null}
        记录 v{selected.recordVersion}
      </div>
      {!entry || stale ? <Button size="small" type="link" onClick={() => openPicker({ ...picker, previewId: selected.interfaceId })}>查看当前定义</Button> : null}
    </div> : null}
    {stale ? <div>{stale}</div> : null}
    {candidates ? <details open={!selected || Boolean(stale)}>
      <summary className="cursor-pointer">接口候选（{candidates}）</summary>
      <ul className={matchPlainListClass}>
        {match.assessments.map(assessment => {
          const { interfaceId, recordVersion } = assessment.candidateRef
          const key = interfaceKey(interfaceId, recordVersion)
          const item = catalog.get(key)
          return item ? <AssessmentItem key={key} assessment={assessment} entry={item} evidence={evidence}
            chosen={selected?.interfaceId === interfaceId && selected.recordVersion === recordVersion}
            editable={editable} savingDraft={savingDraft}
            onPreview={() => openPicker({ ...picker, previewId: interfaceId, previewVersion: recordVersion })}
            onPick={() => choose({ interfaceId, recordVersion, definitionDigest: item.definitionDigest, origin: 'candidate' })} /> : null
        })}
      </ul>
    </details> : !selected ? <div className="text-app-surface-text-muted">
      {match.matchStatus === 'search_incomplete' ? '检索不完整，未返回候选接口。'
        : match.matchStatus === 'unmatched' ? '本轮检索未找到匹配接口。' : '服务端未返回候选接口。'}
    </div> : null}
    {editable || savingDraft ? <div className={matchActionsClass}>
      <Button size="small" disabled={!editable} onClick={() => openPicker(picker)}>{selected ? '从接口库更换' : '从接口库补选'}</Button>
      {selected ? <Button size="small" disabled={!editable} onClick={() => choose(null)}>取消选择</Button> : null}
    </div> : null}
  </section>
}
