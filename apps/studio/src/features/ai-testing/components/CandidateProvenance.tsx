import { CheckOutlined, ClockCircleOutlined, InfoCircleOutlined, LoadingOutlined } from '@ant-design/icons'
import { Tag } from 'antd'
import { candidateModeLabel } from './candidateMeta'
import { formatCompactTime } from '@/utils/format'
import type { GenerationChainStage } from '../api/generationChain.api'
import type { CandidateChainKind, CandidateDetail, CandidateSourceTrace, CandidateSummary, CurrentStage } from '../api/generationCandidates.contract'

export function SourceTraceCard({ sourceTrace, stage, kind, selectedIsCurrent, detailPending, stageLabel }: {
  sourceTrace?: CandidateSourceTrace[]
  stage: GenerationChainStage
  kind: CandidateChainKind
  selectedIsCurrent: boolean
  detailPending: boolean
  stageLabel: (stage: string) => string
}) {
  return <div className="gc-candidate-source">
    <span className="gc-candidate-source-prefix">基于</span>
    {sourceTrace?.length ? sourceTrace.map(item => <span key={`${item.chainKind}:${item.stage}`} className="gc-trace-chip" title={`${stageLabel(item.stage)} · ${item.sourceKind === 'current' ? '当前采用内容' : '候选'} ${item.candidateId}`}>
      {stageLabel(item.stage)}<b>{item.sourceKind === 'current' ? '当前' : '候选'} {item.candidateId.slice(0, 8)}</b>
    </span>) : stage.upstreamStages.length ? (!selectedIsCurrent && detailPending ? <span className="gc-trace-chip">读取来源…</span> : <span className="gc-trace-chip is-danger">来源信息不完整</span>) : <span className="gc-trace-chip">{kind === 'api' ? '接口库接口' : kind === 'ui' ? '源码输入' : '需求材料'}</span>}
    <span className="gc-candidate-source-prefix">产出</span>
  </div>
}

export function RunningCandidateTile() {
  return <div className="gc-candidate-tile pointer-events-none" role="status" aria-label="正在生成新候选">
    <span className="gc-candidate-tile-name"><LoadingOutlined spin aria-hidden />生成中</span>
    <span className="gc-candidate-tile-meta">本次运行 · 完成后显示为候选</span>
  </div>
}

export function AdoptedCard({ current, summary, selectedIsCurrent, disabled, onSelect }: {
  current?: Pick<CurrentStage, 'candidateId' | 'active' | 'invalidatedAt'>
  summary?: CandidateSummary
  selectedIsCurrent: boolean
  disabled?: boolean
  onSelect: () => void
}) {
  return <button type="button" className={`gc-candidate-adopted${selectedIsCurrent ? ' is-selected' : ''}`} aria-label="查看当前内容" aria-pressed={selectedIsCurrent} disabled={disabled} onClick={onSelect}>
    <span className="gc-candidate-adopted-main">
      <span className="gc-candidate-adopted-label"><CheckOutlined aria-hidden />当前采用</span>
      <span className="gc-candidate-adopted-id">{current?.candidateId ? <span className="gc-candidate-mono">{current.candidateId.slice(0, 8)}</span> : '尚未采用'}</span>
      {summary ? <span className="gc-candidate-adopted-time">{formatCompactTime(summary.createdAt)}</span> : null}
      {current?.invalidatedAt ? <Tag color="warning">已采用 · 待更新</Tag> : null}
      {current?.active ? <Tag color="processing">生成中</Tag> : null}
    </span>
    <span className="gc-candidate-adopted-action">{selectedIsCurrent ? '查看中' : '查看'}</span>
  </button>
}

export function RecentCandidates({ items }: { items: CandidateSummary[] }) {
  const recentCandidates = [...items].sort((a, b) => b.createdAt.localeCompare(a.createdAt)).slice(0, 3)
  return recentCandidates.length ? <section className="gc-candidate-info-card" aria-label="最近生成">
    <div className="gc-candidate-info-head"><ClockCircleOutlined aria-hidden />最近生成</div>
    {recentCandidates.map(item => <div className="gc-candidate-activity-row" key={item.candidateId}>
      <span className="gc-candidate-activity-time">{formatCompactTime(item.createdAt)}</span>
      <span className="gc-candidate-activity-mode">{candidateModeLabel(item)}</span>
      <span className="gc-candidate-activity-id">{item.candidateId.slice(0, 8)}</span>
      {item.isCurrent ? <span className="gc-candidate-activity-current">当前</span> : null}
    </div>)}
  </section> : null
}


export function CandidateEvidenceCard({ sourceTrace, stage, kind, selectedIsCurrent, current, candidate, stageLabel }: {
  sourceTrace?: CandidateSourceTrace[]
  stage: GenerationChainStage
  kind: CandidateChainKind
  selectedIsCurrent: boolean
  current?: CurrentStage
  candidate?: CandidateDetail
  stageLabel: (stage: string) => string
}) {
  const sourceLabel = sourceTrace?.length
    ? sourceTrace.map(item => stageLabel(item.stage)).join(' · ')
    : stage.upstreamStages.length ? '上游候选' : kind === 'api' ? '接口库' : kind === 'ui' ? '源码仓库' : '需求材料'
  const generationLabel = selectedIsCurrent
    ? current?.candidateId ? '当前采用内容' : '—'
    : candidate?.generationMode === 'trial' ? '候选试生成'
      : candidate?.derivedFromCandidateId ? '编辑派生'
        : stage.upstreamStages.length ? '当前上游' : '直接生成'
  const basisSources = selectedIsCurrent ? current?.basisSources : candidate?.basisSources
  const basisLabel = basisSources?.length
    ? `${basisSources.slice(0, 3).map(item => `${stageLabel(item.stage)} ${item.candidateId.slice(0, 8)}`).join(' · ')}${basisSources.length > 3 ? ` 等 ${basisSources.length} 项` : ''}`
    : '依据未记录'
  const basisTitle = basisSources?.length
    ? basisSources.map(item => `${stageLabel(item.stage)} · 候选 ${item.candidateId} · 快照 ${item.snapshotId}`).join('\n')
    : undefined
  return <section className="gc-candidate-info-card" aria-label="来源与依据">
    <div className="gc-candidate-info-head"><InfoCircleOutlined aria-hidden />来源与依据</div>
    <div className="gc-candidate-info-row"><span>来源</span><strong>{sourceLabel}</strong></div>
    {!selectedIsCurrent ? <div className="gc-candidate-info-row"><span>生成方式</span><strong>{generationLabel}</strong></div> : null}
    <div className="gc-candidate-info-row"><span>依据</span><strong title={basisTitle}>{basisLabel}</strong></div>
  </section>
}

export function CandidateModeTag({ candidate }: { candidate?: CandidateSummary }) {
  const mode = candidate && candidateModeLabel(candidate)
  return mode && mode !== '生成'
    ? <span className={`gc-candidate-pill${mode === '试生成' ? ' is-trial' : ''}`}>{mode}</span>
    : null
}
