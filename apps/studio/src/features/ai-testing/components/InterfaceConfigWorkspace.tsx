import { PlusOutlined } from '@ant-design/icons'
import { Alert, Button, Modal, Spin } from 'antd'
import { useState } from 'react'
import { createPortal } from 'react-dom'
import { ApiError } from '@/shared/api/request'
import { ActionButton } from '@/shared/components/ActionButton'
import { MethodBadge } from '@/shared/components/MethodBadge'
import { randomId } from '@/shared/utils/crypto'
import { INTERFACE_CONFIG_LABEL } from '../api/interfaceConfig.api'
import { formatAttemptWarnings, useAttemptActivityLog } from '../hooks/useCaptureActivity'
import { configErrorLabel, useConfigCandidate, useConfigCandidateReady } from '../hooks/useInterfaceConfig'
import { configSaveSource, useConfigWorkspace, type ConfigSaveSource, type InterfaceConfigWorkspaceProps } from '../hooks/useConfigWorkspace'
import { addCommand, savedReceipt, useRemovalFlow, type RemovalReview } from '../hooks/useInterfaceConfigAside'
import { GenerationArtifactFrame } from './GenerationArtifactFrame'
import { InterfaceCaptureList } from './InterfaceCaptureList'
import { CaptureEmptyPanel, CaptureFailedPanel, CaptureRunningPanel } from './InterfaceCaptureStatusViews'
import { CandidateRail, StageActions } from './InterfaceConfigSidebar'
import { InterfaceLibraryPickerModal } from './InterfaceLibraryPickerModal'
import chainStyles from '../styles/generation-chain.module.css'
import canvasStyles from '../styles/generation-canvas.module.css'
import configStyles from '../styles/interface-config-workspace.module.css'

type PickerSession = {
  sessionId: string
  requirementId: string
  viewKey: string
  candidateId?: string
  source?: ConfigSaveSource
  existingInterfaceIds: readonly string[]
}

function ConfigReadNotice({ queries: { current, candidate, adoption }, awaiting, error, isCurrent }: {
  queries: ReturnType<typeof useConfigWorkspace>['state']
  awaiting: boolean
  error: unknown
  isCurrent: boolean
}) {
  if (awaiting) {
    return (
      <Alert type={current.error ? 'warning' : 'info'} showIcon
        title={current.isFetching ? '已采用，正在同步当前版本' : '当前采用版本尚未同步'}
        description={current.error ? configErrorLabel(current.error) : undefined}
        action={<Button size="small" loading={current.isFetching} onClick={() => void adoption.retry()}>重试读取当前版本</Button>} />
    )
  }
  return error ? (
    <Alert type="error" showIcon title={configErrorLabel(error)}
      action={<Button size="small" onClick={() => void (isCurrent ? current.refetch() : candidate.refetch())}>重试读取</Button>} />
  ) : null
}

function RemovalModalBody({ review }: { review: RemovalReview }) {
  const { item, fromCurrent, editable, hadLegacyGraph } = review
  const pathText = item.fullPath?.trim() || item.path?.trim() || item.interfaceId
  const method = item.method?.trim().toUpperCase()
  const baseNote = fromCurrent
    ? '当前查看的是已采用版本，移出后将自动派生新候选，原当前采用版本保持不变（可随时切回原版本）。'
    : !editable
      ? '当前候选已冻结，移出后将自动派生新候选，原候选保持不变（可随时切回原候选）。'
      : '移出后将即时更新当前候选清单。'

  return (
    <div className="space-y-3 text-sm">
      <div className="rounded-lg border border-(--srf-card-border) bg-(--srf-card-meta-bg) p-2.5">
        <div className={configStyles.itemHead}>
          {method ? <MethodBadge method={method} className={configStyles.methodBadge} /> : null}
          <strong className="text-[13px] text-(--srf-text) [overflow-wrap:anywhere]">{item.name || '不可用接口'}</strong>
        </div>
        <code className="mt-1 block font-mono text-xs text-(--srf-text-secondary) [overflow-wrap:anywhere]">{pathText}</code>
        <div className="mt-1.5 flex flex-wrap items-center gap-2 text-xs text-(--srf-text-secondary)">
          <span>{item.softwareRepositoryName || '未关联仓库'}</span>
          <span>{item.source === 'manual' ? '手动添加' : '自动捕获'}</span>
          <span>{item.availability === 'available' ? '可用' : '已不可用'}</span>
        </div>
      </div>
      <p className="m-0 text-xs leading-relaxed text-(--srf-text-secondary)">{baseNote}</p>
      {editable && item.source === 'automatic' ? (
        <Alert type="warning" showIcon
          title="该接口为自动捕获项，移出后无法直接恢复自动来源、命中理由与原文引文；如需重新纳入，需从接口库重新手动添加。" />
      ) : null}
      {editable && hadLegacyGraph ? (
        <Alert type="warning" showIcon
          title="该历史候选包含旧版关联配置，移出后服务端会同步清理该接口关联的旧步骤与连线，且无法通过重新添加恢复。" />
      ) : null}
    </div>
  )
}

function RemovalNoticeAlert({ removal }: { removal: ReturnType<typeof useRemovalFlow> }) {
  const notice = removal.visibleRemovalNotice
  if (!notice) return null
  if (notice.derived) {
    return (
      <Alert type="info" showIcon closable onClose={() => removal.setRemovalNotice(undefined)}
        title={`已将「${notice.name}」移出配置并派生新候选 ${notice.candidateId.slice(0, 8)}`}
        description="原版本保持不变，保留原来源、命中依据与历史配置。"
        action={notice.originCandidateId ? (
          <Button size="small" disabled={!removal.canReturnToOrigin} onClick={removal.returnToOrigin}>返回原版本</Button>
        ) : undefined} />
    )
  }
  const description = removal.noticeVersionChanged
    ? '当前候选版本已变化，无法直接针对此移出执行恢复。'
    : notice.losslessUndo
      ? '该手动添加项已从当前候选清单移除，可撤销移出。'
      : notice.itemAvailability === 'unavailable'
        ? '该不可用接口已从当前候选清单移除。'
        : notice.hadLegacyGraph
          ? '该历史候选已即时更新并同步清理关联旧步骤与连线；当前契约不支持无损撤销，如需重新纳入请手动重新添加。'
          : '该自动捕获接口已移出；当前契约不支持无损恢复自动来源、命中理由与原文引文，如需重新纳入可重新手动添加。'

  const action = notice.losslessUndo
    ? removal.undoAlreadyPresent
      ? <span className="text-xs">接口已在选集中</span>
      : <Button size="small" disabled={!removal.canUndoRemoval} onClick={() => void removal.undoRemoval()}>撤销移出</Button>
    : notice.itemAvailability === 'available'
      ? removal.undoAlreadyPresent
        ? <span className="text-xs">接口已在选集中</span>
        : <Button size="small" disabled={!removal.canReAddManual} onClick={() => void removal.reAddManual()}>重新手动添加</Button>
      : undefined

  return (
    <Alert type="info" showIcon closable onClose={() => removal.setRemovalNotice(undefined)}
      title={`已将「${notice.name}」移出配置（即时写入）`}
      description={description}
      action={action} />
  )
}

function CaptureNotices({
  workspace, running, showRunningPanel, onShowRunning, warningMessages, visibleAddedNotice, onDismissAdded,
  removal, currentDetailError, canChange, onRetryCurrentDetail,
}: {
  workspace: ReturnType<typeof useConfigWorkspace>
  running: boolean
  showRunningPanel: boolean
  onShowRunning: () => void
  warningMessages: string[]
  visibleAddedNotice?: { candidateId: string; count: number; derived: boolean }
  onDismissAdded: () => void
  removal: ReturnType<typeof useRemovalFlow>
  currentDetailError: boolean
  canChange: boolean
  onRetryCurrentDetail: () => void
}) {
  const { state, awaitingCurrent, isCurrentView, continuation, recovery, readError } = workspace
  return (
    <div className="shrink-0 space-y-2 border-b border-(--srf-card-border) bg-(--app-shell-bg) px-4 py-2 empty:hidden">
      {running && !showRunningPanel ? (
        <Alert type="info" showIcon title="后台正在执行接口捕获…"
          action={<Button size="small" onClick={onShowRunning}>查看捕获进度</Button>} />
      ) : null}
      {continuation ? (
        <Alert showIcon type={continuation.errorCode || continuation.errorMessage ? 'warning' : 'success'}
          title={continuation.attemptId ? '已采用，可查看本次提取' : continuation.errorMessage || continuation.errorCode ? '已采用，配置提取未启动' : '已采用'}
          description={continuation.errorMessage} />
      ) : null}
      {isCurrentView && recovery.isError && !continuation && !(recovery.error instanceof ApiError && recovery.error.status === 404) ? (
        <Alert showIcon type="warning" title="配置提取记录读取失败" action={<Button size="small" onClick={() => void recovery.refetch()}>重试读取</Button>} />
      ) : null}
      <ConfigReadNotice queries={state} awaiting={awaitingCurrent} error={readError} isCurrent={isCurrentView} />
      {warningMessages.map(text => <Alert key={text} type="info" showIcon title={text} />)}
      {visibleAddedNotice ? (
        <Alert type="success" showIcon closable onClose={onDismissAdded}
          title={`已手动添加 ${visibleAddedNotice.count} 个接口（即时写入）`}
          description={visibleAddedNotice.derived
            ? `已派生新候选 ${visibleAddedNotice.candidateId.slice(0, 8)}，可在右侧阶段栏采用。`
            : `已写入候选 ${visibleAddedNotice.candidateId.slice(0, 8)}，可在右侧阶段栏采用并生成接口用例。`} />
      ) : null}
      <RemovalNoticeAlert removal={removal} />
      {removal.restoredNotice ? <Alert type="success" showIcon closable title={removal.restoredNotice} onClose={removal.dismissRestored} /> : null}
      {currentDetailError && canChange ? (
        <Alert type="warning" showIcon title="读取当前版本编辑令牌失败"
          action={<Button size="small" onClick={onRetryCurrentDetail}>重试读取</Button>} />
      ) : null}
    </div>
  )
}

function RemovalConfirmModal({ removal, busy, errorMessage }: {
  removal: ReturnType<typeof useRemovalFlow>
  busy: boolean
  errorMessage?: string
}) {
  return (
    <Modal open={Boolean(removal.removalTarget)} title="移出当前接口配置？" className={`tp-surface ${configStyles.surface}`}
      okText={removal.needsReview ? '重新确认移出' : '确认移出'} cancelText="取消" destroyOnHidden
      okButtonProps={{ danger: true, loading: busy && !removal.removalUncertain, disabled: !removal.canConfirmRemoval }}
      onOk={() => void removal.confirmRemoval()} onCancel={removal.closeRemoval}>
      {removal.pendingReview ? (
        <p className="m-0 mb-2 text-xs text-(--srf-text-secondary) [overflow-wrap:anywhere]">
          {removal.pendingReview.candidateId ? `原请求候选 ${removal.pendingReview.candidateId}` : '原请求来源为历史配置'}
        </p>
      ) : null}
      {removal.removalTarget ? <RemovalModalBody review={removal.removalTarget} /> : null}
      {removal.versionChanged ? <Alert className="mt-3" type="warning" showIcon title="配置版本已变化，请重新核对后确认。" /> : null}
      {removal.reviewUnavailable ? <Alert className="mt-3" type="warning" showIcon title="当前配置版本无法复核此接口，请刷新后重新发起。" /> : null}
      {removal.removalUncertain ? (
        <Alert className="mt-3" type="warning" showIcon title="移除结果尚未确认"
          description="请求可能已送达。请先重试上次请求，避免重复派生候选或重复移除。"
          action={<Button size="small" onClick={() => void removal.retryRemoval()}>重试上次请求</Button>} />
      ) : null}
      {removal.removalFailure ? <Alert className="mt-3" type="error" showIcon title={errorMessage} /> : null}
    </Modal>
  )
}

function CaptureHeader({
  autoCount, manualCount, totalCount, isCurrentView, currentId, shownId, hasSeed, busy, fetching, canChange, canMutate,
  onRefresh, onOpenPicker,
}: {
  autoCount: number; manualCount: number; totalCount: number; isCurrentView: boolean; currentId?: string | null
  shownId?: string | null; hasSeed: boolean; busy: boolean; fetching: boolean; canChange: boolean; canMutate: boolean
  onRefresh: () => void; onOpenPicker: () => void
}) {
  return (
    <header className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-(--srf-divider) bg-(--srf-card) px-4 py-2.5">
      <div className="inline-flex flex-wrap items-center gap-1.5 text-xs tabular-nums text-(--srf-text-secondary)" aria-label="捕获接口统计">
        <span>自动捕获 <b className="font-semibold text-(--srf-text)">{autoCount}</b> 个关联接口</span>
        <span aria-hidden>·</span>
        <span>手动添加 <b className="font-semibold text-(--srf-text)">{manualCount}</b> 个</span>
        <span aria-hidden>·</span>
        <span>共 <b className="font-semibold text-(--srf-text)">{totalCount}</b> 个已选接口</span>
        {isCurrentView && currentId ? <span className={configStyles.sourcePill} data-tone="ready">当前采用</span>
          : shownId ? <span className={configStyles.sourcePill} data-tone="accent">候选 {shownId.slice(0, 8)}</span>
            : hasSeed ? <span className={configStyles.sourcePill}>历史配置</span> : null}
      </div>
      <div className="flex shrink-0 flex-wrap items-center gap-2">
        <ActionButton operation="refresh" size="small" disabled={busy} loading={fetching} onClick={onRefresh} />
        {canChange ? (
          <Button type="primary" size="small" icon={<PlusOutlined aria-hidden />} disabled={!canMutate}
            onClick={onOpenPicker}>从接口库手动添加</Button>
        ) : null}
      </div>
    </header>
  )
}

export function InterfaceConfigWorkspace(props: InterfaceConfigWorkspaceProps) {
  const { actorId, projectId, requirementId, open, onClose, inspectorContainer, inspectorActionContainer } = props
  const workspace = useConfigWorkspace(props)
  const {
    state, slot, currentId, awaitingCurrent, isCurrentView, list, shownId, selected, seed, editable,
    canChange, canGenerate, busy, selectionBusy, localError, setLocalError, readError, generate, save, replay, selectVersion, viewKey,
  } = workspace
  const { current, candidate, candidates, candidateId, attempt, result, pending, error, running, latest, exact } = state
  const [pickerSession, setPickerSession] = useState<PickerSession>()
  const [addedNotice, setAddedNotice] = useState<{ candidateId: string; count: number; derived: boolean }>()
  const [dismissedFailureId, setDismissedFailureId] = useState<string>()
  const [inspectListWhileRunningId, setInspectListWhileRunningId] = useState<string>()
  const currentDetail = useConfigCandidate(requirementId, isCurrentView ? shownId ?? undefined : undefined, open && Boolean(shownId) && canChange)
  const sourceDetail = isCurrentView ? currentDetail.data : selected
  const source = sourceDetail?.candidateId === shownId ? configSaveSource(sourceDetail) : undefined
  const candidateReady = useConfigCandidateReady(requirementId, shownId)
  const canMutate = canChange && !busy && !running && !readError
  const canMutateVersion = canMutate && candidateReady && (!shownId || Boolean(source))
  const removal = useRemovalFlow({
    actorId, requirementId, list, shownId: shownId ?? undefined, isCurrentView, editable: Boolean(editable),
    viewKey, source, canRemove: canMutateVersion, selectionBusy, save, replay, selectVersion, pending, error, setLocalError,
    reviewConfig: candidateReady ? (shownId ? sourceDetail?.interfaceConfig : list) : undefined,
  })
  const uncertainAdd = pending?.uncertain ? addCommand(pending.command) : undefined
  const pickerVersionChanged = Boolean(pickerSession && (
    pickerSession.requirementId !== requirementId || pickerSession.viewKey !== viewKey ||
    pickerSession.candidateId !== (shownId ?? undefined) ||
    pickerSession.source?.expectedCandidateToken !== source?.expectedCandidateToken ||
    pickerSession.source?.expectedAttemptId !== source?.expectedAttemptId
  ))
  const activityEntries = useAttemptActivityLog(attempt, running)
  const items = list?.items ?? []
  const autoCount = items.filter(item => item.source === 'automatic').length
  const manualCount = items.length - autoCount
  const warningMessages = attempt?.status === 'succeeded' ? formatAttemptWarnings(attempt.warnings) : []
  const visibleAddedNotice = addedNotice && addedNotice.candidateId === shownId ? addedNotice : undefined
  const showRunningPanel = running && inspectListWhileRunningId !== (attempt?.attemptId ?? 'active')
  const showFailedPanel = !running && attempt?.status === 'failed' && dismissedFailureId !== attempt.attemptId
  const zeroHitEmpty = Boolean((list && !items.length) || (!list && attempt?.status === 'empty'))
  const emptyRematchRetryId = !shownId && !list && !seed && attempt?.status === 'empty' ? attempt.attemptId : undefined

  function refresh() {
    if (awaitingCurrent) { void state.adoption.retry(); return }
    void (isCurrentView ? current.refetch() : candidate.refetch())
    if (isCurrentView && currentDetail.isEnabled) void currentDetail.refetch()
    void latest.refetch()
    if (exact.isEnabled) void exact.refetch()
  }

  function openPicker() {
    if (!canMutateVersion) return
    setLocalError(undefined)
    setPickerSession({
      sessionId: randomId(), requirementId, viewKey, candidateId: shownId ?? undefined, source,
      existingInterfaceIds: list?.interfaceIds ?? [],
    })
  }

  async function handleAddInterfaces(interfaceIds: string[]): Promise<boolean> {
    if (!pickerSession || pickerVersionChanged || uncertainAdd) return false
    const receipt = savedReceipt(await save({ addInterfaceIds: interfaceIds }, pickerSession.source, pickerSession.viewKey))
    if (!receipt) return false
    setPickerSession(undefined)
    if (attempt?.status === 'failed') setDismissedFailureId(attempt.attemptId)
    setAddedNotice({ candidateId: receipt.candidateId, count: interfaceIds.length, derived: receipt.kind === 'derive' })
    return true
  }

  async function replayAdd() {
    if (!uncertainAdd) return
    const count = uncertainAdd.ids.length
    const receipt = savedReceipt(await replay())
    if (!receipt) return
    setPickerSession(undefined)
    if (attempt?.status === 'failed') setDismissedFailureId(attempt.attemptId)
    setAddedNotice({ candidateId: receipt.candidateId, count, derived: receipt.kind === 'derive' })
  }

  const others = candidates.data?.items.filter(item => item.candidateId !== currentId && item.candidateId !== candidateId) ?? []
  const latestCandidate = (result?.status === 'succeeded' ? result.candidateId : undefined) ?? undefined
  const hasLatestTile = Boolean(latestCandidate && !others.some(item => item.candidateId === latestCandidate) &&
    latestCandidate !== currentId && latestCandidate !== candidateId)
  const footer = (
    <StageActions workspace={workspace} running={running} readError={readError}
      onRetryRemoval={removal.retryId ? () => removal.requestRemoval(removal.retryId!) : undefined}
      canRetryRemoval={canMutateVersion} replayRemoval={removal.replayRemoval}
      replayAdd={uncertainAdd ? replayAdd : undefined} />
  )

  return (
    <>
      <GenerationArtifactFrame open={open} hideHeader={Boolean(inspectorContainer)} title={INTERFACE_CONFIG_LABEL} onCancel={onClose}
        className={`${chainStyles.scope} ${canvasStyles.scope} generation-chain-modal`}>
        <div className={`tp-surface ${configStyles.surface} flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden bg-(--srf-card)`}>
          <CaptureHeader autoCount={autoCount} manualCount={manualCount} totalCount={items.length}
            isCurrentView={isCurrentView} currentId={currentId} shownId={shownId} hasSeed={Boolean(seed)}
            busy={busy} fetching={isCurrentView ? current.isFetching : candidate.isFetching}
            canChange={canChange} canMutate={canMutateVersion} onRefresh={refresh} onOpenPicker={openPicker} />

          <CaptureNotices workspace={workspace} running={running} showRunningPanel={showRunningPanel}
            onShowRunning={() => setInspectListWhileRunningId(undefined)} warningMessages={warningMessages}
            visibleAddedNotice={visibleAddedNotice} onDismissAdded={() => setAddedNotice(undefined)}
            removal={removal} currentDetailError={currentDetail.isError} canChange={canChange}
            onRetryCurrentDetail={() => void currentDetail.refetch()} />

          {awaitingCurrent || readError ? null
            : showRunningPanel ? (
              <CaptureRunningPanel attempt={attempt} entries={activityEntries} existingCount={items.length}
                refreshing={latest.isFetching || exact.isFetching}
                onRefresh={() => { void latest.refetch(); if (exact.isEnabled) void exact.refetch() }}
                onInspectList={items.length ? () => setInspectListWhileRunningId(attempt?.attemptId ?? 'active') : undefined} />
            ) : current.isPending || (!isCurrentView && candidate.isPending) ? (
              <div className="flex min-h-[260px] flex-1 items-center justify-center"><Spin /></div>
            ) : showFailedPanel && attempt ? (
              <CaptureFailedPanel attempt={attempt} existingCount={items.length} canGenerate={canGenerate} canAdd={canMutateVersion}
                busy={busy} onRetry={() => generate({ mode: 'retry', retryAttemptId: attempt.attemptId })} onOpenLibrary={openPicker}
                onViewExisting={items.length ? () => setDismissedFailureId(attempt.attemptId) : undefined} />
            ) : !list || !items.length ? (
              <CaptureEmptyPanel zeroHit={zeroHitEmpty} canGenerate={canGenerate} canAdd={canMutateVersion}
                unifiedEnabled={Boolean(slot?.capabilities?.unifiedEnabled)} matchEnabled={Boolean(slot?.capabilities?.matchEnabled)}
                busy={busy} rematchDisabled={!emptyRematchRetryId && !isCurrentView && !workspace.base} onOpenLibrary={openPicker}
                onRematch={() => generate(emptyRematchRetryId ? { mode: 'empty_fallback', retryAttemptId: emptyRematchRetryId } : { mode: 'rematch' })} />
            ) : (
              <InterfaceCaptureList key={`${shownId ?? 'root'}:${isCurrentView ? 'current' : 'candidate'}`}
                items={items} isCurrentView={isCurrentView} canRemove={canMutateVersion}
                restoredId={removal.visibleRestoredReceipt?.interfaceId}
                restoredLabel={removal.visibleRestoredReceipt?.mode === 'undo' ? '已恢复' : '已重新添加'}
                onRemove={removal.requestRemoval} />
            )}
        </div>
        {!inspectorActionContainer ? footer : null}
      </GenerationArtifactFrame>

      {open && inspectorContainer ? createPortal(
        <CandidateRail workspace={workspace} others={others} latestCandidate={latestCandidate} hasLatestTile={hasLatestTile} running={running} />,
        inspectorContainer,
      ) : null}
      {open && inspectorActionContainer ? createPortal(footer, inspectorActionContainer) : null}

      <InterfaceLibraryPickerModal key={pickerSession?.sessionId ?? 'closed'} open={Boolean(pickerSession)}
        projectId={projectId} requirementId={requirementId}
        existingInterfaceIds={pickerSession?.existingInterfaceIds ?? list?.interfaceIds ?? []} saving={busy}
        versionChanged={pickerVersionChanged}
        uncertainAdd={Boolean(uncertainAdd && pickerSession && uncertainAdd.candidateId === pickerSession.candidateId)}
        errorMessage={pickerSession ? (localError ?? error?.message) : undefined}
        onReplayAdd={uncertainAdd ? replayAdd : undefined}
        onCancel={() => setPickerSession(undefined)} onConfirm={handleAddInterfaces} />
      <RemovalConfirmModal removal={removal} busy={busy} errorMessage={localError ?? error?.message} />
    </>
  )
}
