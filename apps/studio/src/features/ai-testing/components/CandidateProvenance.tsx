import { CheckOutlined, ClockCircleOutlined, LoadingOutlined } from '@ant-design/icons'
import { Tag } from 'antd'
import { candidateModeLabel } from './candidateMeta'
import { formatCompactTime } from '@/utils/format'
import type { GenerationChainStage } from '../api/generationChain.api'
import type { CandidateChainKind, CandidateSourceTrace, CandidateSummary, CurrentStage } from '../api/generationCandidates.contract'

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

export function AdoptedCard({ current, summary, selectedIsCurrent, onSelect }: {
  current?: CurrentStage
  summary?: CandidateSummary
  selectedIsCurrent: boolean
  onSelect: () => void
}) {
  return <button type="button" className={`gc-candidate-adopted${selectedIsCurrent ? ' is-selected' : ''}`} aria-label="查看当前内容" aria-pressed={selectedIsCurrent} onClick={onSelect}>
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
