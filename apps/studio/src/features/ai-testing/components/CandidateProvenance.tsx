import { CheckOutlined, ClockCircleOutlined, InfoCircleOutlined, LoadingOutlined } from '@ant-design/icons'
import { Button, Tag } from 'antd'
import type { ReactNode } from 'react'
import { candidateLabel, candidateModeLabel, generationTooltipText } from './candidateMeta'
import { DockCompactGenerateButton, DockHintBar, type DockGenerateConfig } from './CandidateDockActions'
import { formatCompactTime } from '@/utils/format'
import type { GenerationChainStage } from '../api/generationChain.api'
import type { CandidateChainKind, CandidateDetail, CandidateSourceTrace, CandidateSummary, CurrentStage } from '../api/generationCandidates.contract'
import type { UiRecordedCasesArtifact } from '../api/uiRecorded.contract'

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
    </span>) : stage.upstreamStages.length ? (!selectedIsCurrent && detailPending ? <span className="gc-trace-chip">读取来源…</span> : <span className="gc-trace-chip is-danger">来源信息不完整</span>) : <span className="gc-trace-chip">{kind === 'api' ? '接口库接口' : kind === 'ui' ? '功能用例' : '需求材料'}</span>}
    <span className="gc-candidate-source-prefix">产出</span>
  </div>
}

export function RunningCandidateTile({ onSelect }: { onSelect?: () => void }) {
  if (onSelect) {
    return <button type="button" className="gc-candidate-tile" aria-label="查看正在生成的新候选" onClick={onSelect}>
      <span className="gc-candidate-tile-name"><LoadingOutlined spin aria-hidden />生成中</span>
      <span className="gc-candidate-tile-meta">本次运行 · 完成后显示为候选</span>
    </button>
  }
  return <div className="gc-candidate-tile pointer-events-none" role="status" aria-label="正在生成新候选">
    <span className="gc-candidate-tile-name"><LoadingOutlined spin aria-hidden />生成中</span>
    <span className="gc-candidate-tile-meta">本次运行 · 完成后显示为候选</span>
  </div>
}

export function RunningFocusCard({ activeRunId }: { activeRunId?: string }) {
  return <section className="gc-candidate-focus" aria-label="当前查看">
    <div className="gc-candidate-focus-head">
      <span className="gc-candidate-focus-kind"><span aria-hidden="true" />生成中</span>
      <span className="gc-candidate-focus-id">
        {activeRunId ? <span className="gc-candidate-mono">{activeRunId.slice(0, 8)}</span> : '本次运行'}
      </span>
      <span className="gc-candidate-pill is-trial">运行中</span>
    </div>
    <div className="gc-candidate-focus-meta">本次运行正在生成新候选，完成后自动显示为候选。</div>
  </section>
}

export function CandidateImportDock({ kind, allImported, loading, onOpenImport, generate, extra }: {
  kind: CandidateChainKind
  allImported: boolean
  loading: boolean
  onOpenImport: () => void
  generate?: DockGenerateConfig
  extra?: ReactNode
}) {
  const importHint = `${kind === 'function' ? '按模块归入功能测试集' : kind === 'ui' ? '导入项目 UI 用例库' : '导入到所选正式目标'}；先预览同名冲突，确认后写入正式用例库。`
  const generationHint = generate ? generationTooltipText(generate.trialAvailable) : '录制结果采用后可导入。'
  const tooltip = `${generationHint} ${importHint}`
  return <section className="gc-candidate-dock" aria-label="导入正式用例">
    <DockHintBar text={allImported ? '该版本全部用例已导入' : '生成先入候选 · 导入先预览冲突'}
      tooltip={allImported ? generationHint : tooltip} />
    <div className="gc-candidate-primary-row">
      {generate && <DockCompactGenerateButton generate={generate} />}
      {!allImported && <Button className="gc-candidate-primary" type="primary" loading={loading} onClick={onOpenImport}>预览并导入</Button>}
    </div>
    {extra}
  </section>
}

export function AdoptedCard({ current, summary, selectedIsCurrent, disabled, onSelect }: {
  current?: Pick<CurrentStage, 'candidateId' | 'active' | 'invalidatedAt'>
  summary?: CandidateSummary
  selectedIsCurrent: boolean
  disabled?: boolean
  onSelect: () => void
}) {
  const hasAdopted = Boolean(current?.candidateId)
  return <button type="button" className={`gc-candidate-adopted${selectedIsCurrent ? ' is-selected' : ''}`} aria-label="查看当前内容" aria-pressed={selectedIsCurrent} disabled={disabled || (!hasAdopted && !selectedIsCurrent)} onClick={onSelect}>
    <span className="gc-candidate-adopted-main">
      <span className={hasAdopted ? 'gc-candidate-adopted-label' : 'inline-flex items-center gap-1 text-[11px] font-semibold text-[var(--app-surface-text-muted)] whitespace-nowrap'}>
        {hasAdopted ? <CheckOutlined aria-hidden /> : null}当前采用
      </span>
      <span className="gc-candidate-adopted-id">{current?.candidateId ? <span className="gc-candidate-mono">{current.candidateId.slice(0, 8)}</span> : '尚未采用'}</span>
      {summary ? <span className="gc-candidate-adopted-time">{formatCompactTime(summary.createdAt)}</span> : null}
      {current?.invalidatedAt ? <Tag color="warning">已采用 · 待更新</Tag> : null}
      {current?.active ? <Tag color="processing">生成中</Tag> : null}
    </span>
    {hasAdopted ? <span className="gc-candidate-adopted-action">{selectedIsCurrent ? '查看中' : '查看'}</span> : null}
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


export function CandidateEvidenceCard({ sourceTrace, stage, kind, selectedIsCurrent, current, candidate, uiRecordedCases, stageLabel, onLatest }: {
  sourceTrace?: CandidateSourceTrace[]
  stage: GenerationChainStage
  kind: CandidateChainKind
  selectedIsCurrent: boolean
  current?: CurrentStage
  onLatest?: () => void
  candidate?: CandidateDetail
  uiRecordedCases?: UiRecordedCasesArtifact | null
  stageLabel: (stage: string) => string
}) {
  const sourceLabel = sourceTrace?.length
    ? sourceTrace.map(item => stageLabel(item.stage)).join(' · ')
    : stage.upstreamStages.length ? '上游候选' : kind === 'api' ? '接口库' : kind === 'ui' ? '功能用例与 UI 环境' : '需求材料'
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
  const uiRepo = uiRecordedCases?.sourceRepository
  const uiSourceLabel = uiRecordedCases
    ? uiRepo
      ? `${uiRepo.pathWithNamespace}${uiRepo.sourceConsulted ? ' · 已参考源码' : ' · 未参考源码'}`
      : '纯浏览器 · 未参考源码'
    : undefined
  return <section className="gc-candidate-info-card" aria-label="来源与依据">
    <div className="gc-candidate-info-head"><InfoCircleOutlined aria-hidden />来源与依据</div>
    {selectedIsCurrent && current?.upstreamDrift?.length ? <div className="text-xs text-app-status-warning-text">
      {current.upstreamDrift.map(item => {
        const same = item.usedCandidateId === item.currentCandidateId
        const used = same ? item.usedSnapshotId : item.usedCandidateId
        const latest = same ? item.currentSnapshotId : item.currentCandidateId
        return <p key={item.chainKind + item.stage}>上游【{stageLabel(item.stage)}】{item.status === 'cleared' ? '已清空' : `已切换为新版本 ${latest?.slice(0, 8)}`}，当前采用内容仍基于旧版 {used.slice(0, 8)}</p>
      })}
      {onLatest && !current.active && <Button size="small" onClick={onLatest}>基于最新上游生成新候选</Button>}
    </div> : null}
    <div className="gc-candidate-info-row"><span>来源</span><strong>{sourceLabel}</strong></div>
    {uiRecordedCases ? <>
      <div className="gc-candidate-info-row">
        <span>测试环境</span>
        <strong title={uiRecordedCases.baseUrl}>
          {uiRecordedCases.environmentName} · {uiRecordedCases.writeMode === 'read_only' ? '只读安全模式' : '允许写操作'}
        </strong>
      </div>
      <div className="gc-candidate-info-row">
        <span>源码参考</span>
        <strong title={uiRepo?.commit}>{uiSourceLabel}</strong>
      </div>
    </> : null}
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

export function CandidateVersionTiles({ items, showRunning, pending, onSelect }: {
  items: CandidateSummary[]
  showRunning: boolean
  pending: boolean
  onSelect: (id: string) => void
}) {
  if (!items.length && !showRunning) {
    return pending ? null : <p className="gc-candidate-empty">暂无其他候选，生成后会显示在这里。</p>
  }
  return (
    <div className="gc-candidate-grid" role="group" aria-label="选择候选版本">
      {showRunning ? <RunningCandidateTile onSelect={() => onSelect('running')} /> : null}
      {items.map(item => (
        <button
          key={item.candidateId}
          type="button"
          className="gc-candidate-tile"
          onClick={() => onSelect(item.candidateId)}
          title={`${candidateLabel(item)}${item.disposition === 'rejected' ? ' · 已拒绝' : ''}`}
        >
          <span className="gc-candidate-tile-name">候选 {item.candidateId.slice(0, 8)}</span>
          <span className="gc-candidate-tile-meta">{candidateModeLabel(item)} · {formatCompactTime(item.createdAt)}</span>
          {item.disposition === 'rejected' ? <span className="gc-candidate-tile-state">已拒绝</span> : null}
        </button>
      ))}
    </div>
  )
}
