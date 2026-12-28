import { SearchOutlined } from '@ant-design/icons'
import { Button, Input, Select } from 'antd'
import { useState } from 'react'
import type { UiRecordedCaseItem, UiRecordedCasesArtifact } from '../api/uiRecorded.contract'
import { canImportRecording, replayEvidence, REPLAY_RESULTS } from '../utils/uiRecorded'
import { RecordingImportNote, UiRecordedCaseStatusNote } from './UiRecordedCaseStatusNote'
import { CaseMappingPanel, CaseReplayPanel, CaseScriptPanel } from './UiRecordedReviewPanels'

type StatusFilter = 'all' | UiRecordedCaseItem['status']
type DetailTab = 'mapping' | 'replay' | 'script'

const STATUS_META: Record<
  UiRecordedCaseItem['status'],
  { label: string; dotClass: string; pillClass: string }
> = {
  verified: {
    label: '已验证',
    dotClass: 'bg-[var(--ant-color-success)]',
    pillClass:
      'border-[color-mix(in_srgb,var(--ant-color-success)_38%,transparent)] bg-[color-mix(in_srgb,var(--ant-color-success)_14%,transparent)] text-[var(--ant-color-success)]',
  },
  partial: {
    label: '部分覆盖',
    dotClass: 'bg-[var(--app-accent)]',
    pillClass:
      'border-[var(--app-accent-border)] bg-[var(--app-accent-surface)] text-[var(--app-accent)]',
  },
  blocked: {
    label: '已阻塞',
    dotClass: 'bg-[var(--ant-color-error)]',
    pillClass:
      'border-[color-mix(in_srgb,var(--ant-color-error)_38%,transparent)] bg-[color-mix(in_srgb,var(--ant-color-error)_12%,transparent)] text-[var(--ant-color-error)]',
  },
  suspected_defect: {
    label: '疑似缺陷',
    dotClass: 'bg-[var(--ant-color-warning)]',
    pillClass:
      'border-[color-mix(in_srgb,var(--ant-color-warning)_38%,transparent)] bg-[color-mix(in_srgb,var(--ant-color-warning)_14%,transparent)] text-[var(--ant-color-warning)]',
  },
}

const COVERAGE_LABELS: Record<UiRecordedCaseItem['coverage'], string> = {
  full: '完全覆盖',
  partial: '部分覆盖',
  excluded: '排除',
}

function CaseDetailTabs({
  item,
  tab,
  onTabChange,
}: {
  item: UiRecordedCaseItem
  tab: DetailTab
  onTabChange: (tab: DetailTab) => void
}) {
  const replay = replayEvidence(item)
  const hasTrace = Boolean(replay?.tracePath)
  const hasScreenshot = Boolean(replay?.stepResults.some(step => step.screenshotPath))

  return (
    <div className="flex flex-wrap items-center justify-between gap-3">
      <div className="flex items-center gap-5">
        {(
          [
            { key: 'mapping', label: '功能步骤对齐', count: `${item.stepMapping.length}` },
            {
              key: 'replay',
              label: '独立回放证据',
              count: replay ? `${replay.stepResults.length} 步` : '未执行',
            },
            { key: 'script', label: '录制步骤脚本', count: `${item.stepsJson.length}` },
          ] as const
        ).map(entry => {
          const active = tab === entry.key
          return (
            <button
              key={entry.key}
              type="button"
              aria-pressed={active}
              onClick={() => onTabChange(entry.key)}
              className={`relative inline-flex cursor-pointer items-center gap-1.5 border-0 bg-transparent px-0.5 pt-1.5 pb-2.5 text-xs transition-colors ${
                active
                  ? 'font-semibold text-[var(--app-surface-text)] after:absolute after:inset-x-0 after:bottom-[-1px] after:h-[2px] after:rounded-t-[2px] after:bg-[var(--app-accent)]'
                  : 'text-[var(--app-surface-text-muted)] hover:text-[var(--app-surface-text)]'
              }`}
            >
              <span>{entry.label}</span>
              <span
                className={`rounded-full px-1.5 py-0 font-mono text-[11px] leading-[17px] ${
                  active
                    ? 'bg-[var(--app-accent-surface)] text-[var(--app-accent)]'
                    : 'bg-[var(--app-surface-chip)] text-[var(--app-surface-text-muted)]'
                }`}
              >
                {entry.count}
              </span>
            </button>
          )
        })}
      </div>

      {replay ? (
        <div className="flex items-center gap-3 pb-2 text-[11.5px] text-[var(--app-surface-text-muted)]">
          <span className={`inline-flex items-center gap-1.5 ${hasTrace ? '' : 'opacity-60'}`}>
            <span
              className={`h-1.5 w-1.5 rounded-full ${
                hasTrace ? 'bg-[var(--ant-color-success)]' : 'bg-[var(--app-surface-text-muted)]'
              }`}
            />
            {hasTrace ? '有 Trace' : '无 Trace'}
          </span>
          <span className={`inline-flex items-center gap-1.5 ${hasScreenshot ? '' : 'opacity-60'}`}>
            <span
              className={`h-1.5 w-1.5 rounded-full ${
                hasScreenshot ? 'bg-[var(--ant-color-success)]' : 'bg-[var(--app-surface-text-muted)]'
              }`}
            />
            {hasScreenshot ? '有截图' : '无截图'}
          </span>
        </div>
      ) : null}
    </div>
  )
}

function CaseDetail({
  item,
  showImportNote,
  onRetry,
}: {
  item: UiRecordedCaseItem
  showImportNote: boolean
  onRetry?: (ids: string[]) => void
}) {
  const [tab, setTab] = useState<DetailTab>('mapping')
  const [focusStepSignal, setFocusStepSignal] = useState<{ order: number; nonce: number } | null>(null)
  const { metrics } = item
  const replay = replayEvidence(item)
  const meta = STATUS_META[item.status]
  const coverageLabel = COVERAGE_LABELS[item.coverage]
  const showSeparateCoverage = Boolean(coverageLabel && coverageLabel !== meta.label)
  const replayStatusText = replay ? (REPLAY_RESULTS[replay.status] ?? replay.status) : '未执行'
  const rawTitle = item.name || item.functionCaseTitle
  const titleAlreadyHasModule = Boolean(
    item.module && (rawTitle.startsWith(`【${item.module}】`) || rawTitle.startsWith(item.module)),
  )

  const replayOk = replay?.status === 'success'
  const replayFailed = replay?.status === 'failed' || replay?.status === 'error'
  const replayDurationText =
    replay?.durationMs != null
      ? replay.durationMs >= 1000
        ? `${(replay.durationMs / 1000).toFixed(1)}s`
        : `${replay.durationMs} ms`
      : null

  const jumpToFailedStep = (order: number) => {
    setTab('mapping')
    setFocusStepSignal(prev => ({ order, nonce: (prev?.nonce ?? 0) + 1 }))
  }

  return (
    <article className="flex min-h-0 min-w-0 flex-1 flex-col bg-[var(--app-surface)]">
      <div className="flex shrink-0 flex-col border-b border-[var(--app-surface-divider)] bg-[var(--app-list-toolbar-bg)]/75 px-5 pt-3.5">
        <div className="flex min-w-0 flex-wrap items-center justify-between gap-3 pb-3">
          <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
            {item.module && !titleAlreadyHasModule ? (
              <span className="shrink-0 rounded-[5px] border border-[var(--app-surface-border)] bg-[var(--app-surface-chip)] px-1.5 py-0.5 text-[11px] font-medium text-[var(--app-surface-text-muted)]">
                {item.module}
              </span>
            ) : null}
            <strong className="min-w-0 text-[15px] leading-snug tracking-[-0.01em] text-[var(--app-surface-text)]">
              {rawTitle}
            </strong>
            <span
              className={`inline-flex shrink-0 items-center gap-1.5 rounded-full border px-2 py-0.5 text-[11.5px] font-medium leading-tight ${meta.pillClass}`}
            >
              <span className={`h-1.5 w-1.5 rounded-full ${meta.dotClass}`} />
              {meta.label}
            </span>
            {showSeparateCoverage ? (
              <span className="inline-flex shrink-0 items-center rounded-full border border-[var(--app-surface-border)] bg-[var(--app-surface-chip)] px-2 py-0.5 text-[11px] font-medium leading-tight text-[var(--app-surface-text-muted)]">
                {coverageLabel}
              </span>
            ) : null}
          </div>

          <div className="flex shrink-0 flex-wrap items-center gap-2 text-[11.5px]">
            <div className="inline-flex flex-wrap items-center gap-2 rounded-[6px] border border-[var(--app-surface-border)] bg-[var(--app-surface)] px-2.5 py-1 tabular-nums text-[var(--app-surface-text-muted)]">
              <span className="inline-flex items-center gap-1.5 font-medium text-[var(--app-surface-text)]">
                <span
                  className={`h-1.5 w-1.5 rounded-full ${
                    replayOk
                      ? 'bg-[var(--ant-color-success)]'
                      : replayFailed
                        ? 'bg-[var(--ant-color-error)]'
                        : 'bg-[var(--app-surface-text-muted)]'
                  }`}
                />
                独立回放 · {replayStatusText}
              </span>
              {replayDurationText ? (
                <span className="whitespace-nowrap font-mono text-[var(--app-surface-text)]">{replayDurationText}</span>
              ) : null}
              <span aria-hidden className="text-[var(--app-surface-border)]">
                |
              </span>
              <span>
                修复 <b className="font-medium tabular-nums text-[var(--app-surface-text)]">{item.repairRounds}</b> 轮
              </span>
              <span aria-hidden className="text-[var(--app-surface-border)]">
                |
              </span>
              <span className="font-mono text-[11px]">
                探索 {(metrics.exploreDurationMs / 1000).toFixed(1)}s · {metrics.llmCalls} LLM
              </span>
            </div>
            {onRetry ? (
              <Button size="small" onClick={() => onRetry([item.functionCaseId])}>
                重试此用例
              </Button>
            ) : null}
          </div>
        </div>

        {showImportNote ? <RecordingImportNote item={item} /> : null}
        <UiRecordedCaseStatusNote item={item} statusLabel={meta.label} onJumpToStep={jumpToFailedStep} />
        <CaseDetailTabs item={item} tab={tab} onTabChange={setTab} />
      </div>

      <div className="min-h-0 flex-1 overflow-auto px-5 py-4 [overflow-wrap:anywhere]">
        {tab === 'mapping' ? (
          <CaseMappingPanel
            item={item}
            focusStepSignal={focusStepSignal}
            onOpenReplay={replay ? () => setTab('replay') : undefined}
          />
        ) : tab === 'replay' ? (
          <CaseReplayPanel item={item} />
        ) : (
          <CaseScriptPanel item={item} />
        )}
      </div>
    </article>
  )
}

export function UiRecordedReviewView({
  artifact,
  onRetry,
}: {
  artifact: UiRecordedCasesArtifact
  onRetry?: (ids: string[]) => void
}) {
  const [selectedId, setSelectedId] = useState('')
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('all')
  const [query, setQuery] = useState('')
  const { cases } = artifact
  const trimmedQuery = query.trim().toLowerCase()
  const filteredCases = cases.filter(item => {
    if (statusFilter !== 'all' && item.status !== statusFilter) return false
    if (
      trimmedQuery &&
      !item.functionCaseTitle.toLowerCase().includes(trimmedQuery) &&
      !(item.name ?? '').toLowerCase().includes(trimmedQuery) &&
      !(item.module ?? '').toLowerCase().includes(trimmedQuery)
    ) {
      return false
    }
    return true
  })
  const selected =
    filteredCases.find(item => item.functionCaseId === selectedId) ?? filteredCases[0]
  const failed = filteredCases.filter(item => !canImportRecording(item))
  const importableCount = cases.filter(canImportRecording).length
  const showCaseRail = cases.length > 1

  const filterOptions = [
    { value: 'all' as const, label: `全部 (${cases.length})` },
    ...(
      Object.entries(STATUS_META) as [
        UiRecordedCaseItem['status'],
        (typeof STATUS_META)['verified'],
      ][]
    ).map(([status, meta]) => ({
      value: status,
      label: `${meta.label} (${cases.filter(item => item.status === status).length})`,
    })),
  ]

  return (
    <section
      aria-label="录制结果"
      className="flex min-h-0 flex-1 overflow-hidden bg-[var(--app-surface)] max-md:flex-col"
    >
      {showCaseRail ? (
        <nav
          aria-label="录制用例"
          className="flex min-h-0 w-[264px] shrink-0 flex-col border-r border-[var(--app-surface-divider)] bg-[var(--app-surface)] max-md:max-h-56 max-md:w-full max-md:border-r-0 max-md:border-b"
        >
          <div className="flex shrink-0 flex-col gap-2 border-b border-[var(--app-surface-divider)] bg-[var(--app-list-toolbar-bg)] px-3 py-2">
            <div className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-2">
              <div className="flex items-baseline gap-1.5">
                <strong className="shrink-0 text-xs text-[var(--app-surface-text)]">用例</strong>
                <span className="truncate text-[11px] tabular-nums text-[var(--app-surface-text-muted)]">
                  {importableCount}/{cases.length} 可导入
                </span>
              </div>
              <Select<StatusFilter>
                size="small"
                aria-label="按状态筛选"
                value={statusFilter}
                onChange={setStatusFilter}
                options={filterOptions}
                className="w-[108px] shrink-0"
                popupMatchSelectWidth={136}
              />
            </div>
            {cases.length > 8 ? (
              <Input
                size="small"
                allowClear
                prefix={<SearchOutlined />}
                aria-label="搜索录制用例"
                placeholder="搜索用例名称 / 模块"
                value={query}
                onChange={event => setQuery(event.target.value)}
              />
            ) : null}
          </div>

          <div className="min-h-0 flex-1 overflow-y-auto">
            {filteredCases.map(item => {
              const meta = STATUS_META[item.status]
              const isSelected = selected === item
              const importable = canImportRecording(item)
              const replay = replayEvidence(item)
              return (
                <button
                  key={item.functionCaseId}
                  type="button"
                  aria-pressed={isSelected}
                  title={item.functionCaseTitle}
                  onClick={() => setSelectedId(item.functionCaseId)}
                  className={`flex w-full cursor-pointer flex-col gap-1.5 border-0 border-b border-l-2 border-solid border-b-[var(--app-list-row-border)] px-3 py-2.5 text-left transition-colors ${
                    isSelected
                      ? 'border-l-[var(--app-accent)] bg-[var(--app-accent-surface)]'
                      : 'border-l-transparent bg-transparent hover:bg-[var(--app-surface-hover)]'
                  }`}
                >
                  <div className="flex items-start gap-2">
                    <span className={`mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full ${meta.dotClass}`} />
                    <span
                      className={`line-clamp-2 min-w-0 flex-1 break-all text-xs leading-snug text-[var(--app-surface-text)] ${
                        isSelected ? 'font-semibold' : 'font-medium'
                      }`}
                    >
                      {item.functionCaseTitle}
                    </span>
                  </div>
                  <div className="flex items-center gap-1.5 pl-3.5 text-[11px] tabular-nums text-[var(--app-surface-text-muted)]">
                    <span
                      className={`inline-flex items-center rounded border px-1.5 py-0 text-[10px] font-medium leading-tight ${meta.pillClass}`}
                    >
                      {meta.label}
                    </span>
                    <span>{importable ? '可导入' : '不可导入'}</span>
                    {!replay ? (
                      <span className="ml-auto">未执行</span>
                    ) : replay.durationMs != null ? (
                      <span className="ml-auto font-mono text-[10.5px]">{replay.durationMs} ms</span>
                    ) : null}
                  </div>
                </button>
              )
            })}
          </div>

          {onRetry && failed.length > 0 ? (
            <div className="shrink-0 border-t border-[var(--app-surface-divider)] bg-[var(--app-list-toolbar-bg)] px-3 py-2">
              <Button
                size="small"
                block
                onClick={() => onRetry(failed.map(item => item.functionCaseId))}
              >
                重试失败用例（{failed.length}）
              </Button>
            </div>
          ) : null}
        </nav>
      ) : null}

      {selected ? (
        <CaseDetail key={selected.functionCaseId} item={selected} showImportNote={!showCaseRail} onRetry={onRetry} />
      ) : (
        <p role="status" className="m-auto px-3 py-8 text-center text-xs text-[var(--app-surface-text-muted)]">
          当前条件下无匹配用例
        </p>
      )}
    </section>
  )
}
