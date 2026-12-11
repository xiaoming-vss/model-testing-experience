import { PlusOutlined } from '@ant-design/icons'
import { Button } from 'antd'
import { useState } from 'react'
import { createPortal } from 'react-dom'
import { ActionButton } from '@/shared/components/ActionButton'
import { randomId } from '@/shared/utils/crypto'
import { INTERFACE_CONFIG_LABEL } from '../api/interfaceConfig.api'
import { formatAttemptWarnings, useAttemptActivityLog } from '../hooks/useCaptureActivity'
import { useConfigCandidate, useConfigCandidateReady } from '../hooks/useInterfaceConfig'
import { configSaveSource, useConfigWorkspace, type InterfaceConfigWorkspaceProps } from '../hooks/useConfigWorkspace'
import { addCommand, savedReceipt, useRemovalFlow } from '../hooks/useInterfaceConfigAside'
import { useInterfaceCaptureFilters } from '../hooks/useInterfaceCaptureFilters'
import { useLegacySourcesController } from '../hooks/useLegacySourcesController'
import { GenerationArtifactFrame } from './GenerationArtifactFrame'
import {
  CaptureWorkspaceFooter,
  InterfaceCaptureFilterControls,
  InterfaceCaptureList,
} from './InterfaceCaptureList'
import { CaptureStatusSurface, type CaptureEmptyKind } from './InterfaceCaptureStatusViews'
import { WorkspaceModals, type PickerSession } from './InterfaceConfigModals'
import { CaptureNotices } from './InterfaceConfigNotices'
import { CandidateRail, StageActions } from './InterfaceConfigSidebar'
import { LegacySourcesPanel } from './LegacySourcesPanel'
import chainStyles from '../styles/generation-chain.module.css'
import canvasStyles from '../styles/generation-canvas.module.css'
import configStyles from '../styles/interface-config-workspace.module.css'

function CaptureToolbarActions({
  busy, fetching, canChange, canMutate, onRefresh, onOpenPicker,
}: {
  busy: boolean; fetching: boolean; canChange: boolean; canMutate: boolean; onRefresh: () => void; onOpenPicker: () => void
}) {
  return (
    <div className="ms-auto flex max-w-full shrink-0 flex-wrap items-center justify-end gap-2">
      <ActionButton operation="refresh" size="small" disabled={busy} loading={fetching} onClick={onRefresh} />
      {canChange ? (
        <Button type="primary" size="small" icon={<PlusOutlined aria-hidden />} disabled={!canMutate}
          onClick={onOpenPicker}>从接口库手动添加</Button>
      ) : null}
    </div>
  )
}

function CaptureMainContent({
  workspace, filters, removal, legacyPanelProps, showList, showAmbiguousBody, showRunningPanel,
  showFailedPanel, isLoading, emptyKind, emptyRematchRetryId, activityEntries, canMutateVersion,
  onInspectRunning, onDismissFailure, onOpenPicker, onCreateEmpty,
}: {
  workspace: ReturnType<typeof useConfigWorkspace>
  filters: ReturnType<typeof useInterfaceCaptureFilters>
  removal: ReturnType<typeof useRemovalFlow>
  legacyPanelProps: Parameters<typeof LegacySourcesPanel>[0]
  showList: boolean
  showAmbiguousBody: boolean
  showRunningPanel: boolean
  showFailedPanel: boolean
  isLoading: boolean
  emptyKind: CaptureEmptyKind
  emptyRematchRetryId?: string
  activityEntries: ReturnType<typeof useAttemptActivityLog>
  canMutateVersion: boolean
  onInspectRunning: () => void
  onDismissFailure: (attemptId: string) => void
  onOpenPicker: () => void
  onCreateEmpty?: () => void
}) {
  const { state, slot, awaitingCurrent, isCurrentView, list, readError, hasWritePermission, canGenerate, legacyMatchActive, busy, base, generate } = workspace
  const { attempt, latest, exact, externalAttemptQuery } = state
  const items = list?.items ?? []

  if (showList) {
    return (
      <InterfaceCaptureList items={filters.filtered} hasFilters={filters.hasFilters}
        expandedIds={filters.expandedIds} canRemove={canMutateVersion}
        restoredId={removal.visibleRestoredReceipt?.interfaceId}
        restoredLabel={removal.visibleRestoredReceipt?.mode === 'undo' ? '已恢复' : '已重新添加'}
        onToggleEvidence={filters.toggleEvidence} onResetFilters={filters.resetFilters}
        onRemove={removal.requestRemoval} />
    )
  }
  if (showAmbiguousBody) return <LegacySourcesPanel {...legacyPanelProps} />
  return (
    <CaptureStatusSurface awaitingOrError={awaitingCurrent || Boolean(readError)}
      showRunningPanel={showRunningPanel} isLoading={isLoading} showFailedPanel={showFailedPanel} attempt={attempt}
      activityEntries={activityEntries} existingCount={items.length}
      refreshingAttempt={latest.isFetching || exact.isFetching || externalAttemptQuery.isFetching}
      canGenerate={canGenerate} canAdd={canMutateVersion} busy={busy} emptyKind={emptyKind}
      unifiedEnabled={Boolean(slot?.capabilities?.unifiedEnabled)} matchEnabled={Boolean(slot?.capabilities?.matchEnabled)}
      hasWritePermission={hasWritePermission} legacyMatchActive={legacyMatchActive}
      rematchDisabled={!emptyRematchRetryId && !isCurrentView && !base}
      onRefreshAttempt={() => {
        void latest.refetch()
        if (exact.isEnabled) void exact.refetch()
        if (externalAttemptQuery.isEnabled) void externalAttemptQuery.refetch()
      }}
      onInspectList={onInspectRunning} onRetryFailed={retryAttemptId => generate({ mode: 'retry', retryAttemptId })}
      onOpenPicker={onOpenPicker} onDismissFailure={onDismissFailure} onCreateEmpty={onCreateEmpty}
      onRematch={() => generate(emptyRematchRetryId ? { mode: 'empty_fallback', retryAttemptId: emptyRematchRetryId } : { mode: 'rematch' })} />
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
    canWrite, canChange, isAmbiguousLegacy, busy, selectionBusy, localError, setLocalError, readError, save, replay, selectVersion, viewKey,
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
  const filters = useInterfaceCaptureFilters(items, `${shownId ?? 'root'}:${isCurrentView ? 'current' : 'candidate'}`)
  const warningMessages = attempt?.status === 'succeeded' ? formatAttemptWarnings(attempt.warnings) : []
  const visibleAddedNotice = addedNotice && addedNotice.candidateId === shownId ? addedNotice : undefined
  const showRunningPanel = running && inspectListWhileRunningId !== (attempt?.attemptId ?? 'active')
  const showFailedPanel = !running && attempt?.status === 'failed' && dismissedFailureId !== attempt.attemptId
  const isLoading = current.isPending || (!isCurrentView && candidate.isPending)
  const canShowContent = !awaitingCurrent && !readError && !showRunningPanel && !isLoading && !(showFailedPanel && attempt)
  const showAmbiguousBody = canShowContent && showInlineAmbiguous
  const showList = canShowContent && !showInlineAmbiguous && Boolean(list && items.length)
  const autoZeroHit = Boolean(
    list && !items.length && Boolean(shownId) && sourceDetail?.candidateId === shownId && sourceDetail?.emptyFromCapture === true,
  )
  const emptyKind: CaptureEmptyKind = autoZeroHit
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
          <div role="toolbar" aria-label={showList ? '接口清单筛选与操作' : '接口清单操作'}
            className="flex shrink-0 flex-wrap items-center gap-2 border-b border-(--srf-divider) bg-(--app-list-toolbar-bg) px-4 py-2">
            {showList ? <InterfaceCaptureFilterControls filters={filters} /> : null}
            <CaptureToolbarActions key="capture-toolbar-actions" busy={busy}
              fetching={isCurrentView ? current.isFetching : candidate.isFetching}
              canChange={canChange} canMutate={canMutateVersion} onRefresh={refresh} onOpenPicker={openPicker} />
          </div>

          <CaptureNotices workspace={workspace} running={running} showRunningPanel={showRunningPanel}
            onShowRunning={() => setInspectListWhileRunningId(undefined)} warningMessages={warningMessages}
            visibleAddedNotice={visibleAddedNotice} onDismissAdded={() => setAddedNotice(undefined)}
            removal={removal} currentDetailError={currentDetail.isError} canChange={canChange}
            onRetryCurrentDetail={() => void currentDetail.refetch()}
            onOpenLegacyMatch={options => legacy.setMatchModal(options ?? {})}
            showInlineAmbiguous={showInlineAmbiguous} />

          <CaptureMainContent workspace={workspace} filters={filters} removal={removal} legacyPanelProps={legacy.panelProps}
            showList={showList} showAmbiguousBody={showAmbiguousBody} showRunningPanel={showRunningPanel}
            showFailedPanel={showFailedPanel} isLoading={isLoading} emptyKind={emptyKind}
            emptyRematchRetryId={emptyRematchRetryId} activityEntries={activityEntries} canMutateVersion={canMutateVersion}
            onInspectRunning={() => setInspectListWhileRunningId(attempt?.attemptId ?? 'active')}
            onDismissFailure={setDismissedFailureId} onOpenPicker={openPicker}
            onCreateEmpty={isCurrentView && !currentId && canWrite ? () => void legacy.createEmpty() : undefined} />

          <CaptureWorkspaceFooter showList={showList} filteredCount={filters.filtered.length} totalCount={items.length}
            hasList={Boolean(list)} isLoading={isLoading} awaitingCurrent={awaitingCurrent} hasReadError={Boolean(readError)}
            isCurrentView={isCurrentView} currentId={currentId} shownId={shownId} hasSeed={Boolean(seed)}
            isAmbiguous={showInlineAmbiguous} readOnly={!canChange} zeroHitEmpty={autoZeroHit} />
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
