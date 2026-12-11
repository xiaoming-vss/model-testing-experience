import { PlusOutlined } from '@ant-design/icons'
import { Button, Spin } from 'antd'
import { useState } from 'react'
import { createPortal } from 'react-dom'
import { ActionButton } from '@/shared/components/ActionButton'
import { randomId } from '@/shared/utils/crypto'
import { INTERFACE_CONFIG_LABEL } from '../api/interfaceConfig.api'
import { formatAttemptWarnings, useAttemptActivityLog } from '../hooks/useCaptureActivity'
import { useConfigCandidate, useConfigCandidateReady } from '../hooks/useInterfaceConfig'
import { configSaveSource, useConfigWorkspace, type InterfaceConfigWorkspaceProps } from '../hooks/useConfigWorkspace'
import { addCommand, savedReceipt, useRemovalFlow } from '../hooks/useInterfaceConfigAside'
import { useLegacySourcesController } from '../hooks/useLegacySourcesController'
import { GenerationArtifactFrame } from './GenerationArtifactFrame'
import { InterfaceCaptureList } from './InterfaceCaptureList'
import { CaptureEmptyPanel, CaptureFailedPanel, CaptureRunningPanel } from './InterfaceCaptureStatusViews'
import { WorkspaceModals, type PickerSession } from './InterfaceConfigModals'
import { CaptureNotices } from './InterfaceConfigNotices'
import { CandidateRail, StageActions } from './InterfaceConfigSidebar'
import { LegacySourcesPanel } from './LegacySourcesPanel'
import chainStyles from '../styles/generation-chain.module.css'
import canvasStyles from '../styles/generation-canvas.module.css'
import configStyles from '../styles/interface-config-workspace.module.css'

function CaptureHeader({
  autoCount, manualCount, totalCount, isCurrentView, currentId, shownId, hasSeed, isAmbiguous, busy, fetching, canChange, canMutate,
  onRefresh, onOpenPicker,
}: {
  autoCount: number; manualCount: number; totalCount: number; isCurrentView: boolean; currentId?: string | null
  shownId?: string | null; hasSeed: boolean; isAmbiguous: boolean; busy: boolean; fetching: boolean; canChange: boolean; canMutate: boolean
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
            : hasSeed ? <span className={configStyles.sourcePill}>历史配置</span>
              : isAmbiguous ? <span className={configStyles.sourcePill}>多份历史来源</span> : null}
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

function WorkspaceBody({
  workspace, showRunningPanel, showFailedPanel, showInlineAmbiguous, emptyKind, emptyRematchRetryId,
  activityEntries, canMutateVersion, removal, legacyPanelProps,
  onInspectRunning, onDismissFailure, onOpenPicker, onCreateEmpty,
}: {
  workspace: ReturnType<typeof useConfigWorkspace>
  showRunningPanel: boolean
  showFailedPanel: boolean
  showInlineAmbiguous: boolean
  emptyKind: 'zero_hit' | 'empty_attempt' | 'empty_list' | 'uninitialized'
  emptyRematchRetryId?: string
  activityEntries: ReturnType<typeof useAttemptActivityLog>
  canMutateVersion: boolean
  removal: ReturnType<typeof useRemovalFlow>
  legacyPanelProps: Parameters<typeof LegacySourcesPanel>[0]
  onInspectRunning: () => void
  onDismissFailure: (attemptId: string) => void
  onOpenPicker: () => void
  onCreateEmpty: () => void
}) {
  const {
    state, slot, currentId, awaitingCurrent, isCurrentView, list, shownId, readError,
    hasWritePermission, canWrite, canGenerate, legacyMatchActive, busy, generate,
  } = workspace
  const { current, candidate, attempt, latest, exact, externalAttemptQuery } = state
  const items = list?.items ?? []

  if (awaitingCurrent || readError) return null
  if (showRunningPanel) {
    return (
      <CaptureRunningPanel attempt={attempt} entries={activityEntries} existingCount={items.length}
        refreshing={latest.isFetching || exact.isFetching || externalAttemptQuery.isFetching}
        onRefresh={() => {
          void latest.refetch()
          if (exact.isEnabled) void exact.refetch()
          if (externalAttemptQuery.isEnabled) void externalAttemptQuery.refetch()
        }}
        onInspectList={items.length ? onInspectRunning : undefined} />
    )
  }
  if (current.isPending || (!isCurrentView && candidate.isPending)) {
    return <div className="flex min-h-[260px] flex-1 items-center justify-center"><Spin /></div>
  }
  if (showFailedPanel && attempt) {
    return (
      <CaptureFailedPanel attempt={attempt} existingCount={items.length} canGenerate={canGenerate} canAdd={canMutateVersion}
        busy={busy} onRetry={() => generate({ mode: 'retry', retryAttemptId: attempt.attemptId })} onOpenLibrary={onOpenPicker}
        onViewExisting={items.length ? () => onDismissFailure(attempt.attemptId) : undefined} />
    )
  }
  if (showInlineAmbiguous) return <LegacySourcesPanel {...legacyPanelProps} />
  if (!list || !items.length) {
    return (
      <CaptureEmptyPanel emptyKind={emptyKind} canGenerate={canGenerate} canAdd={canMutateVersion}
        unifiedEnabled={Boolean(slot?.capabilities?.unifiedEnabled)} matchEnabled={Boolean(slot?.capabilities?.matchEnabled)}
        hasWritePermission={hasWritePermission} legacyMatchActive={legacyMatchActive}
        busy={busy} rematchDisabled={!emptyRematchRetryId && !isCurrentView && !workspace.base}
        onOpenLibrary={onOpenPicker}
        onCreateEmpty={isCurrentView && !currentId && canWrite ? onCreateEmpty : undefined}
        onRematch={() => generate(emptyRematchRetryId ? { mode: 'empty_fallback', retryAttemptId: emptyRematchRetryId } : { mode: 'rematch' })} />
    )
  }
  return (
    <InterfaceCaptureList key={`${shownId ?? 'root'}:${isCurrentView ? 'current' : 'candidate'}`}
      items={items} isCurrentView={isCurrentView} canRemove={canMutateVersion} readOnly={!workspace.canChange}
      restoredId={removal.visibleRestoredReceipt?.interfaceId}
      restoredLabel={removal.visibleRestoredReceipt?.mode === 'undo' ? '已恢复' : '已重新添加'}
      onRemove={removal.requestRemoval} />
  )
}

export function InterfaceConfigWorkspace(props: InterfaceConfigWorkspaceProps) {
  const {
    actorId, projectId, requirementId, open, onClose, inspectorContainer, inspectorActionContainer,
    chooseConnection, onOpenLegacyExtraction, extractionFailureRunId,
  } = props
  const workspace = useConfigWorkspace(props)
  const {
    state, currentId, awaitingCurrent, isCurrentView, list, shownId, selected, seed, editable,
    canChange, isAmbiguousLegacy, busy, selectionBusy, localError, setLocalError, readError, save, replay, selectVersion, viewKey,
  } = workspace
  const { current, candidate, candidates, candidateId, attempt, result, pending, error, running, latest, exact, externalAttemptQuery } = state
  const [pickerSession, setPickerSession] = useState<PickerSession>()
  const [addedNotice, setAddedNotice] = useState<{ candidateId: string; count: number; derived: boolean }>()
  const [dismissedFailureId, setDismissedFailureId] = useState<string>()
  const [inspectListWhileRunningId, setInspectListWhileRunningId] = useState<string>()

  const currentDetail = useConfigCandidate(requirementId, isCurrentView ? shownId ?? undefined : undefined, open && Boolean(shownId) && canChange)
  const sourceDetail = isCurrentView ? currentDetail.data : selected
  const source = sourceDetail?.candidateId === shownId ? configSaveSource(sourceDetail) : undefined
  const candidateReady = useConfigCandidateReady(requirementId, shownId)
  const canMutateVersion = canChange && !busy && !running && !readError && candidateReady && (!shownId || Boolean(source))
  const removal = useRemovalFlow({
    actorId, requirementId, list, shownId: shownId ?? undefined, isCurrentView, editable: Boolean(editable),
    viewKey, source, canRemove: canMutateVersion, selectionBusy, save, replay, selectVersion, pending, error, setLocalError,
    reviewConfig: candidateReady ? (shownId ? sourceDetail?.interfaceConfig : list) : undefined,
  })
  const showInlineAmbiguous = Boolean(isCurrentView && !currentId && !seed && isAmbiguousLegacy)
  const openPicker = () => {
    if (!canMutateVersion) return
    setLocalError(undefined)
    setPickerSession({ sessionId: randomId(), requirementId, viewKey, candidateId: shownId ?? undefined, source, existingInterfaceIds: list?.interfaceIds ?? [] })
  }
  const legacy = useLegacySourcesController({ requirementId, open, showInlineAmbiguous, workspace, onOpenPicker: openPicker })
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
  const warningMessages = attempt?.status === 'succeeded' ? formatAttemptWarnings(attempt.warnings) : []
  const visibleAddedNotice = addedNotice && addedNotice.candidateId === shownId ? addedNotice : undefined
  const showRunningPanel = running && inspectListWhileRunningId !== (attempt?.attemptId ?? 'active')
  const showFailedPanel = !running && attempt?.status === 'failed' && dismissedFailureId !== attempt.attemptId
  const autoZeroHit = Boolean(
    list && !items.length && Boolean(shownId) && sourceDetail?.candidateId === shownId && sourceDetail?.emptyFromCapture === true,
  )
  const emptyKind = autoZeroHit
    ? 'zero_hit'
    : list && !items.length
      ? 'empty_list'
      : !list && attempt?.status === 'empty'
        ? 'empty_attempt'
        : 'uninitialized'
  const emptyRematchRetryId = !shownId && !list && !seed && !isAmbiguousLegacy && attempt?.status === 'empty' ? attempt.attemptId : undefined

  const refresh = () => {
    if (awaitingCurrent) { void state.adoption.retry(); return }
    void (isCurrentView ? current.refetch() : candidate.refetch())
    if (isCurrentView && currentDetail.isEnabled) void currentDetail.refetch()
    if (legacy.enabled) legacy.refetch()
    void latest.refetch()
    if (exact.isEnabled) void exact.refetch()
    if (externalAttemptQuery.isEnabled) void externalAttemptQuery.refetch()
  }
  const finishAdd = (receipt: ReturnType<typeof savedReceipt>, count: number) => {
    if (!receipt) return false
    setPickerSession(undefined)
    if (attempt?.status === 'failed') setDismissedFailureId(attempt.attemptId)
    setAddedNotice({ candidateId: receipt.candidateId, count, derived: receipt.kind === 'derive' })
    return true
  }
  const handleAddInterfaces = async (interfaceIds: string[]) =>
    !pickerSession || pickerVersionChanged || uncertainAdd ? false
      : finishAdd(savedReceipt(await save({ addInterfaceIds: interfaceIds }, pickerSession.source, pickerSession.viewKey)), interfaceIds.length)
  const replayAdd = async () => { if (uncertainAdd) finishAdd(savedReceipt(await replay()), uncertainAdd.ids.length) }

  const others = candidates.data?.items.filter(item => item.candidateId !== currentId && item.candidateId !== candidateId) ?? []
  const latestCandidate = (result?.status === 'succeeded' ? result.candidateId : undefined) ?? undefined
  const hasLatestTile = Boolean(latestCandidate && !others.some(item => item.candidateId === latestCandidate) &&
    latestCandidate !== currentId && latestCandidate !== candidateId)
  const footer = (
    <StageActions workspace={workspace} running={running} readError={readError}
      onRetryRemoval={removal.retryId ? () => removal.requestRemoval(removal.retryId!) : undefined}
      canRetryRemoval={canMutateVersion} replayRemoval={removal.replayRemoval}
      replayAdd={uncertainAdd ? replayAdd : undefined}
      onOpenLegacyMatch={runId => legacy.setMatchModal({ runId })} />
  )

  return (
    <>
      <GenerationArtifactFrame open={open} hideHeader={Boolean(inspectorContainer)} title={INTERFACE_CONFIG_LABEL} onCancel={onClose}
        className={`${chainStyles.scope} ${canvasStyles.scope} generation-chain-modal`}>
        <div className={`tp-surface ${configStyles.surface} flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden bg-(--srf-card)`}>
          <CaptureHeader autoCount={autoCount} manualCount={items.length - autoCount} totalCount={items.length}
            isCurrentView={isCurrentView} currentId={currentId} shownId={shownId} hasSeed={Boolean(seed)}
            isAmbiguous={showInlineAmbiguous} busy={busy} fetching={isCurrentView ? current.isFetching : candidate.isFetching}
            canChange={canChange} canMutate={canMutateVersion} onRefresh={refresh} onOpenPicker={openPicker} />
          <CaptureNotices workspace={workspace} running={running} showRunningPanel={showRunningPanel}
            onShowRunning={() => setInspectListWhileRunningId(undefined)} warningMessages={warningMessages}
            visibleAddedNotice={visibleAddedNotice} onDismissAdded={() => setAddedNotice(undefined)}
            removal={removal} currentDetailError={currentDetail.isError} canChange={canChange}
            onRetryCurrentDetail={() => void currentDetail.refetch()}
            onOpenLegacyMatch={options => legacy.setMatchModal(options ?? {})}
            showInlineAmbiguous={showInlineAmbiguous} />
          <WorkspaceBody workspace={workspace} showRunningPanel={showRunningPanel} showFailedPanel={showFailedPanel}
            showInlineAmbiguous={showInlineAmbiguous} emptyKind={emptyKind} emptyRematchRetryId={emptyRematchRetryId}
            activityEntries={activityEntries} canMutateVersion={canMutateVersion} removal={removal}
            legacyPanelProps={legacy.panelProps} onInspectRunning={() => setInspectListWhileRunningId(attempt?.attemptId ?? 'active')}
            onDismissFailure={setDismissedFailureId} onOpenPicker={openPicker} onCreateEmpty={() => void legacy.createEmpty()} />
        </div>
        {!inspectorActionContainer ? footer : null}
      </GenerationArtifactFrame>
      {open && inspectorContainer ? createPortal(
        <CandidateRail workspace={workspace} others={others} latestCandidate={latestCandidate} hasLatestTile={hasLatestTile} running={running}
          onOpenLegacySources={() => legacy.setModalOpen(true)} onOpenLegacyMatch={runId => legacy.setMatchModal({ runId })} />,
        inspectorContainer,
      ) : null}
      {open && inspectorActionContainer ? createPortal(footer, inspectorActionContainer) : null}
      <WorkspaceModals projectId={projectId} requirementId={requirementId} actorId={actorId} listIds={list?.interfaceIds ?? []}
        pickerSession={pickerSession} pickerVersionChanged={pickerVersionChanged} uncertainAdd={uncertainAdd} busy={busy}
        errorMessage={localError ?? error?.message} removal={removal} legacy={legacy} extractionFailureRunId={extractionFailureRunId}
        chooseConnection={chooseConnection} onReplayAdd={replayAdd} onClosePicker={() => setPickerSession(undefined)}
        onAddInterfaces={handleAddInterfaces} onOpenLegacyExtraction={onOpenLegacyExtraction} />
    </>
  )
}
