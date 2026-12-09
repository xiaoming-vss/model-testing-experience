import { RightOutlined, ThunderboltOutlined } from '@ant-design/icons'
import { Button, Drawer, Tag } from 'antd'
import { useMemo, useState } from 'react'
import { notify } from '@/shared/utils/toast'
import styles from '../styles/interface-config-workspace.module.css'
import { matchCardNoteClass, matchChipRowClass, matchInlineChipsClass, matchMetaRowClass, matchQuoteTextClass, matchTinyMutedClass } from './interfaceConfigMatchLayout'
import type {
  InterfaceConfigItem,
  InterfaceConfigMatchReport,
  MatchReportAction,
  MatchReportCandidate,
  MatchReportField,
  MatchReportFit,
} from '../api/interfaceConfig.api'

const reasonLabels: Record<string, string> = {
  unmatched: '材料未给出接口',
  search_incomplete: '比较不完整',
  direct_reference_unresolved: '引用接口不存在',
  interface_unavailable: '接口已不可用',
  excluded: '接口已移除',
  not_selected: '接口未入选集',
  version_drift: '定义已更新',
  unbound: '未绑定仓库',
}
const fitLabels: Record<MatchReportFit, string> = {
  direct: '直接引用',
  semantic: '语义匹配',
  possible: '可能匹配',
}
// Only proved differences are field evidence; the tag separates direct support from
// a field-level correspondence the summary could match.
const judgmentLabels: Record<MatchReportField['judgment'], string> = {
  supports: '支持',
  matches: '字段匹配',
}

function actionLabel(action: MatchReportAction) {
  return `${action.verb}${action.object}`
}

function CopyLocator({ locator, quote }: { locator: string; quote?: string }) {
  if (!locator && !quote) return null
  const label = quote ? '引文' : '材料位置'
  async function copy() {
    try {
      await navigator.clipboard.writeText([locator, quote].filter(Boolean).join('\n'))
      notify.success(`已复制${label}`)
    } catch {
      notify.error(`复制失败，请手动选择${label}`)
    }
  }
  return <Button size="small" type="link" className="h-auto p-0 text-[10.5px]" onClick={() => void copy()}>
    {quote ? '复制引文' : '复制位置'}
  </Button>
}

type Props = {
  report: InterfaceConfigMatchReport
  items: InterfaceConfigItem[]
  canAdd: boolean
  busy: boolean
  onLocateInterface: (
    interfaceId: string,
    scenarioId?: string,
    actionId?: string,
    target?: 'action' | 'interface',
    coverageInterfaceIds?: string[],
  ) => void
  onAddInterface: (action: MatchReportAction, candidate: MatchReportCandidate) => void
}

/** Match conclusion above the dependency graph: numbers first, gaps only inside the tabs. */
export function InterfaceConfigMatchSummary({ report, items, canAdd, busy, onLocateInterface, onAddInterface }: Props) {
  const [open, setOpen] = useState(false)
  const [locating, setLocating] = useState(false)
  const [tab, setTab] = useState<'covered' | 'uncovered' | 'evidence'>('covered')
  const byId = useMemo(() => new Map(items.map(item => [item.interfaceId, item])), [items])
  const covered = useMemo(() => report.actions.filter(action => action.coverage.length), [report])
  const uncovered = useMemo(() => report.actions.filter(action => !action.coverage.length), [report])
  // Match hit count, not the selection size: legacy and manual interfaces without
  // match evidence are selected but not matched, so the conclusion must not claim them.
  const matched = useMemo(
    () => new Set(report.actions.flatMap(action => action.coverage.map(link => link.interfaceId))).size,
    [report],
  )
  const evidence = useMemo(() => {
    const groups = new Map<string, { action: MatchReportAction; link: MatchReportAction['coverage'][number] }[]>()
    report.actions.forEach(action => action.coverage.forEach(link => {
      const rows = groups.get(link.interfaceId) ?? []
      rows.push({ action, link })
      groups.set(link.interfaceId, rows)
    }))
    return [...groups.entries()]
  }, [report])
  const total = report.actions.length
  // The interface tab counts interfaces while the action tabs count actions, so each
  // number carries its own unit instead of sharing one ambiguous row.
  const tabs = [
    { key: 'covered' as const, label: '已覆盖动作', count: covered.length, unit: '个动作', warn: false },
    { key: 'uncovered' as const, label: '未覆盖原因', count: uncovered.length, unit: '个动作', warn: true },
    { key: 'evidence' as const, label: '接口依据', count: evidence.length, unit: '个接口', warn: false },
  ]
  function locate(...target: Parameters<Props['onLocateInterface']>) {
    setLocating(true)
    setOpen(false)
    onLocateInterface(...target)
  }

  return <section aria-label="匹配结论" className="min-w-0">
    <button type="button" aria-expanded={open} aria-haspopup="dialog" onClick={() => { setLocating(false); setOpen(true) }}
      className="flex max-w-full flex-wrap items-center gap-x-2 gap-y-1 rounded-lg border border-(--srf-card-border) bg-(--srf-card) px-2.5 py-1.5 text-left text-xs text-(--srf-text) hover:bg-(--srf-hover) focus-visible:outline-2 focus-visible:outline-(--srf-accent)">
      <ThunderboltOutlined className="text-(--srf-accent)" aria-hidden />
      <span>匹配到 <b>{matched}</b> 个接口</span><span aria-hidden>·</span>
      <span>配置选集 <b>{items.length}</b> 个</span><span aria-hidden>·</span>
      <span>覆盖 <b>{covered.length} / {total}</b> 个动作</span><span aria-hidden>·</span>
      <span className={uncovered.length ? 'text-(--app-review-warning-selected-text)' : undefined}>未覆盖 <b>{uncovered.length}</b></span>
      <span className="sr-only">查看匹配明细</span><RightOutlined className="text-(--srf-accent)" aria-hidden />
    </button>
    <Drawer open={open} title="匹配明细" placement="right" size="min(34rem, 100vw)" onClose={() => setOpen(false)}
      className={`tp-surface ${styles.surface}`} focusable={{ focusTriggerAfterClose: !locating }}>
      <div className="flex flex-wrap items-center gap-1 px-3 pt-2" role="group" aria-label="匹配明细">
        {tabs.map(item => <button type="button" key={item.key} aria-pressed={tab === item.key}
          className={`inline-flex h-7 items-center gap-1.5 rounded-md border px-2 text-[11.5px] font-medium focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-[color:var(--srf-accent)] ${
            tab === item.key
              ? 'border-[var(--srf-card-border)] bg-[var(--srf-card)] text-[var(--srf-text)] shadow-sm'
              : 'border-transparent bg-transparent text-[var(--srf-text-secondary)] hover:bg-[var(--srf-hover)] hover:text-[var(--srf-text)]'
          }`}
          onClick={() => setTab(item.key)}>
          {item.label}
          {/* 计数和单位继承 tab 文字色：未激活时是次级色，悬停随 tab 一起提到正文色。 */}
          <span className="inline-flex items-baseline gap-0.5">
            <span className={`tabular-nums ${item.warn && item.count ? 'text-[var(--app-review-warning-text)]' : ''}`}>{item.count}</span>
            <span className="text-[10px]">{item.unit}</span>
          </span>
        </button>)}
      </div>
      <div className="min-w-0 px-3 pb-2">
        {tab === 'covered' && (covered.length
          ? covered.map(action => <CoveredRow key={action.actionId} action={action} byId={byId}
            onLocate={locate} />)
          : <p className="m-0 py-3 text-xs text-[var(--srf-text-secondary)]">暂无已覆盖动作</p>)}
        {tab === 'uncovered' && (uncovered.length
          ? uncovered.map(action => <UncoveredRow key={action.actionId} action={action} canAdd={canAdd} busy={busy}
            onAdd={onAddInterface} onViewEvidence={() => setTab('evidence')} />)
          : <p className="m-0 py-3 text-xs text-[var(--srf-text-secondary)]">所有需求动作都已匹配到接口。</p>)}
        {tab === 'evidence' && (evidence.length
          ? evidence.map(([interfaceId, rows]) => <EvidenceRow key={interfaceId} interfaceId={interfaceId}
            rows={rows} item={byId.get(interfaceId)} onLocate={locate} />)
          : <p className="m-0 py-3 text-xs text-[var(--srf-text-secondary)]">当前配置还没有被匹配覆盖的接口。</p>)}
      </div>
    </Drawer>
  </section>
}

function ActionHeading({ action }: { action: MatchReportAction }) {
  return <span className="flex flex-wrap items-center gap-x-1.5 gap-y-0.5">
    <strong className="text-xs font-semibold text-[var(--srf-text)]">{actionLabel(action)}</strong>
    <span className="text-[10.5px] text-[var(--srf-text-secondary)]">{action.scenarioTitle}</span>
    {action.required ? <Tag className="m-0">必需</Tag> : null}
  </span>
}

function MaterialLine({ action }: { action: MatchReportAction }) {
  const material = action.material[0]
  if (!material) return null
  return <span className="flex flex-wrap items-center gap-1.5 text-[10.5px] text-[var(--srf-text-secondary)]">
    材料 · <code className="[overflow-wrap:anywhere]">{material.locator || material.sourceBlockId}</code>
    <CopyLocator locator={material.locator} />
  </span>
}

function CoveredRow({ action, byId, onLocate }: {
  action: MatchReportAction
  byId: Map<string, InterfaceConfigItem>
  onLocate: Props['onLocateInterface']
}) {
  return <div className="grid grid-cols-[22px_minmax(0,1fr)_auto] items-start gap-2 border-b border-dashed border-[var(--srf-card-border)] px-1 py-2 last:border-0">
    <span className="pt-0.5 text-right text-[10px] tabular-nums text-[var(--srf-text-secondary)]">{action.order}</span>
    <div className="flex min-w-0 flex-col gap-1">
      <ActionHeading action={action} />
      <MaterialLine action={action} />
      <span className={matchInlineChipsClass}>
        {action.coverage.map(link => {
          const item = byId.get(link.interfaceId)
          return <button type="button" key={link.interfaceId}
            aria-label={`定位接口 ${item?.name || link.interfaceId}`}
            className="inline-flex h-6 max-w-full items-center gap-1.5 rounded-md border border-[var(--srf-card-border)] bg-[var(--srf-card)] px-1.5 text-[11px] text-[var(--srf-text-secondary)] hover:border-[var(--srf-accent-border)] hover:bg-[var(--srf-accent-soft)] hover:text-[var(--srf-accent)]"
            onClick={() => onLocate(link.interfaceId, action.scenarioId, action.actionId)}>
            <code className="text-[9.5px] font-semibold text-[var(--srf-text-secondary)]">{item?.method || '—'}</code>
            <span className="truncate">{item?.name || link.interfaceId}</span>
            {link.versionChanged ? <Tag className="m-0" color="warning">定义已更新</Tag> : null}
          </button>
        })}
      </span>
    </div>
    <Button size="small" type="link" className="px-0"
      aria-label={`定位${actionLabel(action)}`}
      onClick={() => onLocate(
        action.coverage[0].interfaceId,
        action.scenarioId,
        action.actionId,
        'action',
        action.coverage.map(link => link.interfaceId),
      )}>定位</Button>
  </div>
}

function driftLabel(candidate: MatchReportCandidate) {
  const { matchedRecordVersion, recordVersion } = candidate
  if (matchedRecordVersion != null && recordVersion != null) return `定义已更新 v${matchedRecordVersion} → v${recordVersion}`
  return recordVersion != null ? `定义已更新 v${recordVersion}` : '定义已更新'
}

function CandidateMeta({ candidate }: { candidate: MatchReportCandidate }) {
  return <span className={matchTinyMutedClass}>
    {[candidate.method, candidate.path].filter(Boolean).join(' ')}
    {candidate.softwareRepositoryName ? ` · ${candidate.softwareRepositoryName}` : ''}
  </span>
}

function UncoveredRow({ action, canAdd, busy, onAdd, onViewEvidence }: {
  action: MatchReportAction
  canAdd: boolean
  busy: boolean
  onAdd: (action: MatchReportAction, candidate: MatchReportCandidate) => void
  onViewEvidence: () => void
}) {
  const material = action.material[0]
  // A truncated comparison carries no directly selectable candidate, so the row can only
  // point at the read-only evidence tab instead of promising a selection change.
  const partial = action.reasonCode === 'search_incomplete'
  const addable = action.candidates.filter(candidate => candidate.status !== 'unbound' && !candidate.selected)
  // Selected assessments the evidence rule could not back still explain the gap; they
  // are judged here but not offered again.
  const selected = action.candidates.filter(candidate => candidate.status !== 'unbound' && candidate.selected)
  // Hits that no longer resolve in this project cannot be added at all.
  const unbound = action.candidates.filter(candidate => candidate.status === 'unbound')
  return <div className="grid grid-cols-[22px_minmax(0,1fr)] items-start gap-2 border-b border-dashed border-[var(--srf-card-border)] px-1 py-2 last:border-0">
    <span className="pt-0.5 text-right text-[10px] tabular-nums text-[var(--srf-text-secondary)]">{action.order}</span>
    <div className="flex min-w-0 flex-col gap-1">
      <span className="flex flex-wrap items-center gap-x-1.5 gap-y-1">
        <strong className="text-xs font-semibold text-[var(--srf-text)]">{actionLabel(action)}</strong>
        <span className="text-[10.5px] text-[var(--srf-text-secondary)]">{action.scenarioTitle}</span>
        {action.reasonCode ? <Tag className="m-0" color="warning">{reasonLabels[action.reasonCode] || '未匹配'}</Tag> : null}
      </span>
      {action.reasonDetail ? <p className="m-0 text-[11px] leading-[1.6] text-[var(--srf-text-secondary)] [overflow-wrap:anywhere]">{action.reasonDetail}</p> : null}
      {material ? <div className={`flex flex-col gap-0.5 ${matchCardNoteClass}`}>
        <span className={matchMetaRowClass}>
          材料 · <code className="[overflow-wrap:anywhere]">{material.locator || material.sourceBlockId}</code>
          <CopyLocator locator={material.locator} />
        </span>
        {material.quote ? <blockquote className={matchQuoteTextClass}>{material.quote}</blockquote> : null}
      </div> : null}
      {addable.map(candidate => <div key={candidate.interfaceId} className={matchChipRowClass}>
        {candidate.status === 'drifted'
          ? <Tag className="m-0" color="warning">{driftLabel(candidate)}</Tag>
          : candidate.status === 'needs_choice'
            ? <Tag className="m-0">证据不足 · {fitLabels[candidate.fit]}</Tag>
            : <Tag className="m-0" color={candidate.fit === 'direct' ? 'blue' : undefined}>{fitLabels[candidate.fit]}</Tag>}
        <Button size="small" disabled={!canAdd || busy}
          aria-label={`补选接口 ${candidate.name || candidate.interfaceId}`}
          title={`${candidate.method} ${candidate.path} · ${candidate.softwareRepositoryName}`}
          onClick={() => onAdd(action, candidate)}>补选 {candidate.name || candidate.interfaceId}</Button>
        <CandidateMeta candidate={candidate} />
      </div>)}
      {selected.map(candidate => <div key={candidate.interfaceId} className={matchChipRowClass}>
        <Tag className="m-0">证据不足 · {fitLabels[candidate.fit]}</Tag>
        <span className="text-[11px] text-[var(--srf-text-secondary)]">{candidate.name || candidate.interfaceId}</span>
        <span className={matchTinyMutedClass}>已在配置选集，未计入覆盖</span>
      </div>)}
      {unbound.map(candidate => <div key={candidate.interfaceId} className={matchChipRowClass}>
        <Tag className="m-0" color="warning">未绑定当前仓库</Tag>
        <span className="text-[11px] text-[var(--srf-text-secondary)]">{candidate.name || candidate.interfaceId}</span>
        <CandidateMeta candidate={candidate} />
      </div>)}
      {!action.candidates.length ? <span className="text-[10.5px] text-[var(--srf-text-secondary)]">
        {partial ? '比较范围不完整，没有可直接补选的接口' : '没有可补选的接口'}
      </span> : null}
      {partial ? <span>
        <Button size="small" type="link" className="h-auto p-0 text-[10.5px]"
          onClick={onViewEvidence}>查看接口依据</Button>
      </span> : null}
    </div>
  </div>
}

function EvidenceRow({ interfaceId, rows, item, onLocate }: {
  interfaceId: string
  rows: { action: MatchReportAction; link: MatchReportAction['coverage'][number] }[]
  item?: InterfaceConfigItem
  onLocate: (interfaceId: string) => void
}) {
  const first = rows[0].link
  return <details className="group border-b border-dashed border-[var(--srf-card-border)] last:border-0">
    <summary className="flex cursor-pointer flex-wrap items-start justify-between gap-2 px-1 py-2 marker:content-none">
      <span className={matchChipRowClass}>
        <code className="text-[9.5px] font-semibold text-[var(--srf-text-secondary)]">{item?.method || '—'}</code>
        <strong className="text-xs font-semibold text-[var(--srf-text)] [overflow-wrap:anywhere]">{item?.name || interfaceId}</strong>
        <code className="text-[10px] text-[var(--srf-text-secondary)] [overflow-wrap:anywhere]">{item?.fullPath || item?.path || interfaceId}</code>
        <Tag className="m-0">{item?.source === 'manual' ? '手动添加' : '自动匹配'}</Tag>
        <Tag className="m-0" color={item?.availability === 'available' ? 'success' : 'warning'}>
          {item?.availability === 'available' ? '可用' : '已不可用'}
        </Tag>
        <Tag className="m-0" color={first.fit === 'direct' ? 'blue' : undefined}>{fitLabels[first.fit]}</Tag>
      </span>
      <span className={`flex flex-none items-center gap-2 ${matchTinyMutedClass}`}>
        {item?.softwareRepositoryName || '未关联仓库'}
        <span>{rows.length} 个动作</span>
        <Button size="small" type="link" className="h-auto p-0"
          onClick={event => { event.preventDefault(); onLocate(interfaceId) }}>定位</Button>
      </span>
    </summary>
    <div className="flex flex-col gap-2 px-1 pb-2">
      {rows.map(({ action, link }) => <div key={action.actionId} className={matchCardNoteClass}>
        <span className="flex flex-wrap items-center gap-1.5 text-[11px] text-[var(--srf-text-secondary)]">
          <Tag className="m-0" color={link.fit === 'direct' ? 'blue' : undefined}>{fitLabels[link.fit]}</Tag>
          来自需求动作「{actionLabel(action)}」
          <span className={matchTinyMutedClass}>{action.scenarioTitle}</span>
        </span>
        {link.fields.length ? <dl className="mt-1 grid gap-0.5">
          {link.fields.map((field, index) => <div key={`${field.dimension}:${index}`} className="grid grid-cols-[72px_minmax(0,1fr)] gap-2 text-[10.5px]">
            <dt className="text-[var(--srf-text-secondary)] [overflow-wrap:anywhere]">{field.fieldPath || field.dimension}</dt>
            <dd className="m-0 text-[var(--srf-text-secondary)] [overflow-wrap:anywhere]">
              <Tag className="m-0 me-1" color={field.judgment === 'supports' ? 'blue' : undefined}>{judgmentLabels[field.judgment]}</Tag>
              {field.note}
            </dd>
          </div>)}
        </dl> : null}
        {link.unverifiedFields ? <p className="m-0 mt-1 text-[10.5px] text-[var(--srf-text-secondary)]">
          另有 {link.unverifiedFields} 项字段差异无法判断，未计为证据
        </p> : null}
        {link.quotes.map((quote, index) => <figure key={`${quote.locator}:${index}`} className="m-0 mt-1 border-s-2 border-[var(--srf-accent-border)] ps-2">
          <blockquote className={matchQuoteTextClass}>{quote.quote}</blockquote>
          <figcaption className={`flex items-center gap-1.5 ${matchTinyMutedClass}`}>
            {quote.locator || '材料'}
            <CopyLocator locator={quote.locator} />
            {quote.quote && <CopyLocator locator={quote.locator} quote={quote.quote} />}
          </figcaption>
        </figure>)}
      </div>)}
    </div>
  </details>
}
