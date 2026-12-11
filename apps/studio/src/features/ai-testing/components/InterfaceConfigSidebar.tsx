import { CheckOutlined, DownOutlined, InfoCircleOutlined, LoadingOutlined, ThunderboltOutlined } from '@ant-design/icons'
import { Alert, Button, Dropdown, Pagination, type MenuProps } from 'antd'
import { formatCompactTime } from '@/utils/format'
import type { InterfaceConfigSummary } from '../api/interfaceConfig.api'
import type { useConfigWorkspace } from '../hooks/useConfigWorkspace'
import { AdoptedCard, RunningCandidateTile } from './CandidateProvenance'
import candidateStyles from '../styles/candidate-workspace.module.css'

const blockedReasonLabels = {
  disabled: '未启用或无执行权',
  stage_active: '存在在途任务',
  ambiguous_legacy_source: '多历史来源需指定基准',
}

function CandidateInfoCard({
  workspace, stageStatusText, unavailableCount, onOpenLegacySources, onOpenLegacyMatch,
}: {
  workspace: ReturnType<typeof useConfigWorkspace>
  stageStatusText: string
  unavailableCount: number
  onOpenLegacySources?: () => void
  onOpenLegacyMatch?: (runId?: string) => void
}) {
  const { slot, isCurrentView, currentId, canWrite, legacySourceState, isAmbiguousLegacy, autoCaptureBlockedReason, state } = workspace
  const { legacyMatchRunId } = state
  const showLegacySourceLink = Boolean(onOpenLegacySources && legacySourceState !== 'none' && !(isCurrentView && !currentId && isAmbiguousLegacy))
  const showLegacyMatchLink = Boolean(onOpenLegacyMatch)

  return (
    <div className="gc-candidate-info-group">
      <section className="gc-candidate-info-card" aria-label="来源与说明">
        <div className="gc-candidate-info-head"><InfoCircleOutlined aria-hidden />捕获与状态</div>
        <div className="gc-candidate-info-row"><span>捕获模式</span><strong>纯接口捕获</strong></div>
        <div className="gc-candidate-info-row">
          <span>阶段状态</span>
          <strong className={stageStatusText === '已采用' ? 'is-ok' : stageStatusText === '失败' || stageStatusText === '旧匹配运行中' ? 'is-warn' : undefined}>{stageStatusText}</strong>
        </div>
        {slot && !canWrite ? (
          <div className="gc-candidate-info-row">
            <span>写入状态</span>
            <strong>只读</strong>
          </div>
        ) : null}
        {legacySourceState !== 'none' ? (
          <div className="gc-candidate-info-row">
            <span>历史来源</span>
            <strong className={isAmbiguousLegacy ? 'is-warn' : undefined}>
              {isAmbiguousLegacy ? '多份来源' : '唯一来源'}
            </strong>
          </div>
        ) : null}
        {autoCaptureBlockedReason ? (
          <div className="gc-candidate-info-row">
            <span>自动捕获</span>
            <strong className={autoCaptureBlockedReason === 'ambiguous_legacy_source' || autoCaptureBlockedReason === 'stage_active' ? 'is-warn' : undefined}>
              {blockedReasonLabels[autoCaptureBlockedReason]}
            </strong>
          </div>
        ) : null}
        {unavailableCount > 0 ? (
          <div className="gc-candidate-info-row">
            <span>不可用接口</span>
            <strong className="is-warn">{unavailableCount} 个（采用前需移出）</strong>
          </div>
        ) : null}
        {showLegacySourceLink || showLegacyMatchLink ? (
          <div className="mt-1 flex flex-wrap gap-1.5 border-t border-(--app-surface-divider) pt-2">
            {showLegacySourceLink ? (
              <Button size="small" onClick={onOpenLegacySources}>查看历史来源</Button>
            ) : null}
            {showLegacyMatchLink ? (
              <Button size="small" onClick={() => onOpenLegacyMatch?.(legacyMatchRunId)}>查看历史匹配</Button>
            ) : null}
          </div>
        ) : null}
      </section>
    </div>
  )
}

export function CandidateRail({
  workspace, others, latestCandidate, hasLatestTile, running, onOpenLegacySources, onOpenLegacyMatch,
}: {
  workspace: ReturnType<typeof useConfigWorkspace>
  others: InterfaceConfigSummary[]
  latestCandidate?: string
  hasLatestTile: boolean
  running: boolean
  onOpenLegacySources?: () => void
  onOpenLegacyMatch?: (runId?: string) => void
}) {
  const {
    seed, isCurrentView, currentId, shownId, list, selected, selectionBusy, selectVersion, slot, state,
    isAmbiguousLegacy, legacyMatchActive,
  } = workspace
  const { candidates, latest, exact, externalAttemptQuery, attempt } = state
  const items = list?.items ?? []
  const autoCount = items.filter(item => item.source === 'automatic').length
  const manualCount = items.length - autoCount
  const unavailableCount = items.filter(item => item.availability === 'unavailable').length
  const currentSummary = candidates.data?.items.find(item => item.isCurrent || item.candidateId === currentId)
  const activeSummary = isCurrentView ? currentSummary : selected
  const createdAt = activeSummary?.createdAt ? formatCompactTime(activeSummary.createdAt) : ''
  const modeLabel = seed ? '历史来源' : isCurrentView && !currentId && isAmbiguousLegacy ? '多份历史来源'
    : activeSummary?.derivedFromCandidateId ? '手动编辑派生'
      : activeSummary ? '自动捕获' : isCurrentView && currentId ? '当前采用' : '未开始'
  const stageStatusText = running ? '匹配中' : legacyMatchActive ? '旧匹配运行中' : attempt?.status === 'failed' ? '失败'
    : isCurrentView && currentId ? '已采用' : shownId ? '待采用' : '未开始'

  return (
    <div className={candidateStyles.scope}>
      <section className="gc-candidate-focus" aria-label="当前查看">
        <div className="gc-candidate-focus-head">
          <span className={`gc-candidate-focus-kind${isCurrentView && currentId ? ' is-current' : ''}`}>
            <span aria-hidden />
            {seed ? '历史选择' : isCurrentView ? '当前采用' : '候选'}
          </span>
          <strong className="gc-candidate-focus-id">
            {shownId ? <span className="gc-candidate-mono">{shownId.slice(0, 8)}</span>
              : seed ? '历史配置' : isAmbiguousLegacy ? '多份历史来源' : '尚未采用'}
          </strong>
          {running ? <span className="gc-candidate-pill is-trial">生成中</span> : null}
          {!isCurrentView && selected?.disposition === 'rejected' ? <span className="gc-candidate-pill is-danger">已拒绝</span> : null}
        </div>
        <div className="gc-candidate-focus-meta">{[modeLabel, createdAt].filter(Boolean).join(' · ')}</div>
        {list ? (
          <div className="gc-candidate-stats" aria-label="内容概况">
            <span><b>{autoCount}</b> 自动捕获</span>
            <span><b>{manualCount}</b> 手动添加</span>
            <span><b>{items.length}</b> 个接口</span>
          </div>
        ) : null}
      </section>

      {!isCurrentView ? (
        <AdoptedCard
          current={slot ?? { candidateId: currentId ?? null, active: false, invalidatedAt: null }}
          summary={currentSummary}
          selectedIsCurrent={false}
          disabled={selectionBusy}
          onSelect={() => selectVersion()}
        />
      ) : null}

      <section className="gc-candidate-candidates" aria-label="候选版本">
        <div className="gc-candidate-section-head">
          <h3>其他候选</h3>
          <span>
            {Math.max(0, (candidates.data?.total ?? 0) - Number(Boolean(currentId)) - Number(!isCurrentView)) + Number(running)} 个
          </span>
        </div>
        {latest.error || exact.error || externalAttemptQuery.error || candidates.error ? (
          <Alert
            type="error"
            title="候选或运行记录读取失败"
            action={
              <Button size="small" onClick={() => {
                void latest.refetch()
                if (exact.error) void exact.refetch()
                if (externalAttemptQuery.error) void externalAttemptQuery.refetch()
                void candidates.refetch()
              }}>重试读取</Button>
            }
          />
        ) : null}
        <div className="gc-candidate-grid">
          {running ? <RunningCandidateTile /> : null}
          {others.map(item => (
            <button type="button" className="gc-candidate-tile" key={item.candidateId} disabled={selectionBusy}
              onClick={() => selectVersion(item.candidateId)}>
              <span className="gc-candidate-tile-name">候选 {item.candidateId.slice(0, 8)}</span>
              <span className="gc-candidate-tile-meta">
                {item.interfaceCount} 个接口
                {item.createdAt ? ` · ${formatCompactTime(item.createdAt)}` : ''}
                {item.disposition === 'rejected' ? ' · 已拒绝' : ''}
              </span>
            </button>
          ))}
          {hasLatestTile ? (
            <Button size="small" disabled={selectionBusy} onClick={() => selectVersion(latestCandidate)}>查看本次候选</Button>
          ) : null}
        </div>
        {!running && !others.length && !hasLatestTile && !candidates.isPending ? (
          <p className="gc-candidate-empty">暂无其他候选</p>
        ) : null}
        {(candidates.data?.total ?? 0) > state.pageSize ? (
          <Pagination size="small" current={state.page} pageSize={state.pageSize} onChange={state.setPage}
            total={candidates.data?.total} showSizeChanger={false} />
        ) : null}
      </section>

      <CandidateInfoCard
        workspace={workspace}
        stageStatusText={stageStatusText}
        unavailableCount={unavailableCount}
        onOpenLegacySources={onOpenLegacySources}
        onOpenLegacyMatch={onOpenLegacyMatch}
      />
    </div>
  )
}

function AdoptSplitControl({
  canContinue, adoptEnabled, busy, disabledReason, onAdopt,
}: {
  canContinue: boolean
  adoptEnabled: boolean
  busy: boolean
  disabledReason: string
  onAdopt: (continueAfter: boolean) => void
}) {
  if (!canContinue) {
    return (
      <Button type="primary" block autoInsertSpace={false} loading={busy} disabled={!adoptEnabled}
        title={adoptEnabled ? '采用当前配置' : disabledReason} onClick={() => onAdopt(false)}>
        仅采用当前配置
      </Button>
    )
  }
  const menuItems: MenuProps['items'] = [
    { key: 'adopt-continue', label: '采用并生成接口用例', disabled: !adoptEnabled },
    { key: 'adopt-only', label: '仅采用当前配置', disabled: !adoptEnabled },
  ]
  return (
    <div className="gc-candidate-split flex min-h-9 overflow-hidden rounded-lg border border-(--button-primary-border) bg-(--button-primary-bg)">
      <button
        type="button"
        className="gc-candidate-split-main inline-flex min-w-0 flex-1 cursor-pointer items-center justify-center gap-1.5 border-0 bg-transparent px-2.5 text-[13px] font-semibold text-(--button-primary-text) transition-colors enabled:hover:bg-(--button-primary-hover-bg) disabled:cursor-not-allowed disabled:text-(--button-disabled-text) focus-visible:outline-2 focus-visible:outline-offset-[-3px] focus-visible:outline-(--button-focus)"
        disabled={!adoptEnabled}
        aria-busy={busy}
        title={adoptEnabled ? '采用当前已选接口并直接生成接口用例' : disabledReason}
        onClick={() => onAdopt(true)}
      >
        {busy ? <LoadingOutlined aria-hidden /> : <CheckOutlined aria-hidden />}
        采用并生成接口用例
      </button>
      <Dropdown
        trigger={['click']}
        placement="topRight"
        disabled={!adoptEnabled}
        menu={{ items: menuItems, onClick: ({ key }) => onAdopt(key === 'adopt-continue') }}
      >
        <button
          type="button"
          className="gc-candidate-split-caret inline-flex w-9 flex-none cursor-pointer items-center justify-center border-0 border-l border-(--button-primary-border) bg-transparent text-[11px] text-(--button-primary-text) transition-colors enabled:hover:bg-(--button-primary-hover-bg) disabled:cursor-not-allowed disabled:text-(--button-disabled-text) focus-visible:outline-2 focus-visible:outline-offset-[-3px] focus-visible:outline-(--button-focus)"
          disabled={!adoptEnabled}
          aria-label="更多采用选项"
          title="更多采用选项"
          aria-haspopup="menu"
        >
          <DownOutlined aria-hidden />
        </button>
      </Dropdown>
    </div>
  )
}

export function StageActions({
  workspace, running, readError, onRetryRemoval, replayRemoval, replayAdd, canRetryRemoval, onOpenLegacyMatch,
}: {
  workspace: ReturnType<typeof useConfigWorkspace>
  running: boolean
  readError: unknown
  onRetryRemoval?: () => void
  replayRemoval?: () => Promise<void>
  replayAdd?: () => Promise<void>
  canRetryRemoval: boolean
  onOpenLegacyMatch?: (runId?: string) => void
}) {
  const {
    state, can, localError, busy, canGenerate, isCurrentView, currentId, seed, isAmbiguousLegacy, legacyMatchActive,
    captureActive, base, generate, list, selected, canReview, canAdopt, adopt, continuation, withConnection,
    retryExtraction, openExtraction, replay,
  } = workspace
  const { pending, error, attempt, legacyMatchRunId } = state
  const items = list?.items ?? []
  const hasUnavailable = items.some(item => item.availability === 'unavailable')
  const showAdoptControl = Boolean(selected && !isCurrentView && canReview && selected.disposition === 'available')
  const adoptEnabled = canAdopt && !busy && !running && !readError && Boolean(selected?.currentAttemptId)
  const adoptDisabledReason = running ? '正在捕获接口，请等待本次完成'
    : !items.length ? '当前已选接口清单为空，至少手动添加 1 个接口后才可采用'
      : hasUnavailable ? '选集包含不可用接口，请先移出后再采用' : '暂不可采用'
  const replayDisabled = pending?.uncertain
    ? !replayRemoval && !replayAdd && (
      pending.command.kind === 'run' || pending.command.kind === 'continueExtraction'
        ? !can('execute')
        : pending.command.kind === 'adopt'
          ? !can('review')
          : !can('write')
    )
    : false
  const autoZeroHit = Boolean(selected?.emptyFromCapture === true)
  const implicitBlocked = isCurrentView && !currentId && !seed && isAmbiguousLegacy
  const rematchDisabled = busy || captureActive || Boolean(readError) || (!isCurrentView && !base) || implicitBlocked

  return (
    <section className={candidateStyles.scope} aria-label="阶段操作">
      <div className="gc-candidate-dock">
        {pending?.uncertain ? (
          <Alert type="warning" showIcon title="上次请求的结果尚未确认" action={
            <Button size="small" disabled={replayDisabled}
              onClick={() => {
                if (replayRemoval) { void replayRemoval(); return }
                if (replayAdd) { void replayAdd(); return }
                void replay()
              }}>
              重试上次请求
            </Button>
          } />
        ) : null}

        {!pending?.uncertain && (localError || error) ? (
          <Alert type="error" showIcon title={localError ?? error?.message}
            action={onRetryRemoval
              ? <Button size="small" disabled={!canRetryRemoval} onClick={onRetryRemoval}>重试移除</Button>
              : legacyMatchRunId && onOpenLegacyMatch
                ? <Button size="small" onClick={() => onOpenLegacyMatch(legacyMatchRunId)}>查看在途旧匹配</Button>
                : undefined} />
        ) : null}

        {attempt?.status === 'failed' || attempt?.status === 'empty' ? (
          <Alert type={attempt.status === 'empty' ? 'info' : 'warning'} showIcon
            title={attempt.status === 'empty' ? '上次捕获未产生新候选' : attempt.errorMessage || '自动捕获未完成'}
            description={attempt.warnings?.length ? '部分仓库或接口未能纳入捕获范围，请核对清单或手动添加。' : undefined}
            action={canGenerate ? (
              <Button size="small" autoInsertSpace={false} disabled={busy || captureActive} onClick={() => generate({ mode: 'retry', retryAttemptId: attempt.attemptId })}>重试</Button>
            ) : undefined} />
        ) : null}

        {showAdoptControl && !running && !items.length ? (
          <Alert type="warning" showIcon title={autoZeroHit ? '未捕获到接口，至少手动添加 1 个接口后才可采用。' : '当前已选接口清单为空，至少手动添加 1 个接口后才可采用。'} />
        ) : showAdoptControl && !running && hasUnavailable ? (
          <Alert type="warning" showIcon title="选集包含不可用接口，请移出后再采用。" />
        ) : null}

        {canGenerate ? (
          <div className="gc-candidate-gen-head">
            <span className="gc-candidate-gen-icon"><ThunderboltOutlined aria-hidden /></span>
            <div className="gc-candidate-gen-copy">
              <strong>生成新版本</strong>
              <span>
                {implicitBlocked
                  ? '存在多份历史来源，请先选定来源或新建候选'
                  : legacyMatchActive
                    ? '旧版匹配运行中，完成后可发起捕获'
                    : '重新捕获需求关联接口'}
              </span>
            </div>
            <Button size="small" type={isCurrentView ? 'primary' : 'default'} loading={running}
              disabled={rematchDisabled} onClick={() => generate({ mode: 'rematch' })}>
              {running ? '匹配中…' : legacyMatchActive ? '旧匹配中…' : '重新匹配'}
            </Button>
          </div>
        ) : null}

        {showAdoptControl ? (
          <AdoptSplitControl canContinue={can('execute')} adoptEnabled={adoptEnabled} busy={busy}
            disabledReason={adoptDisabledReason} onAdopt={continueAfter => void adopt(continueAfter)} />
        ) : null}

        {continuation && !continuation.attemptId && (continuation.errorCode || continuation.errorMessage) && can('execute') && !readError ? (
          <Button disabled={busy} onClick={() => void withConnection(retryExtraction)}>重试提取</Button>
        ) : null}
        {continuation?.attemptId ? <Button onClick={() => openExtraction(continuation)}>查看本次提取</Button> : null}
      </div>
    </section>
  )
}
