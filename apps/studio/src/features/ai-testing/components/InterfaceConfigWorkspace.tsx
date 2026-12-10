import { PlusOutlined } from '@ant-design/icons'
import { Alert, Button, Modal, Spin } from 'antd'
import { useState } from 'react'
import { createPortal } from 'react-dom'
import { ApiError } from '@/shared/api/request'
import { ActionButton } from '@/shared/components/ActionButton'
import { MethodBadge } from '@/shared/components/MethodBadge'
import { INTERFACE_CONFIG_LABEL, type InterfaceConfigItem } from '../api/interfaceConfig.api'
import { formatAttemptWarnings, useAttemptActivityLog } from '../hooks/useCaptureActivity'
import { configErrorLabel, useConfigCandidate, useConfigCandidateReady } from '../hooks/useInterfaceConfig'
import { configSaveSource, useConfigWorkspace, type InterfaceConfigWorkspaceProps } from '../hooks/useConfigWorkspace'
import { savedReceipt, useRemovalFlow } from '../hooks/useInterfaceConfigAside'
import { GenerationArtifactFrame } from './GenerationArtifactFrame'
import { InterfaceCaptureList } from './InterfaceCaptureList'
import { CaptureEmptyPanel, CaptureFailedPanel, CaptureRunningPanel } from './InterfaceCaptureStatusViews'
import { CandidateRail, StageActions } from './InterfaceConfigSidebar'
import { InterfaceLibraryPickerModal } from './InterfaceLibraryPickerModal'
import chainStyles from '../styles/generation-chain.module.css'
import canvasStyles from '../styles/generation-canvas.module.css'
import configStyles from '../styles/interface-config-workspace.module.css'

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

function RemovalModalBody({ item, isCurrentView }: { item: InterfaceConfigItem; isCurrentView: boolean }) {
  const pathText = item.fullPath?.trim() || item.path?.trim() || item.interfaceId
  const method = item.method?.trim().toUpperCase()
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
      <p className="m-0 text-xs leading-relaxed text-(--srf-text-secondary)">
        {isCurrentView
          ? '当前查看的是已采用版本，移出后将自动派生新候选并即时生效，不影响原当前采用；移出后支持一键撤销补回。'
          : '移出后将即时从当前已选接口清单移除，移出后支持一键撤销补回。'}
      </p>
    </div>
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
      {removal.visibleRemovalNotice ? (
        <Alert type="info" showIcon closable onClose={() => removal.setRemovalNotice(undefined)}
          title={`已将「${removal.visibleRemovalNotice.name}」移出配置（即时写入）`}
          description={removal.visibleRemovalNotice.derived
            ? `已派生新候选 ${removal.visibleRemovalNotice.candidateId.slice(0, 8)}，不影响原当前采用。`
            : '该接口已从当前候选清单移除，支持一键撤销补回。'}
          action={removal.undoAlreadyPresent
            ? <span className="text-xs">接口已在选集中</span>
            : <Button size="small" disabled={!removal.canUndoRemoval} onClick={() => void removal.undoRemoval()}>撤销补回</Button>} />
      ) : null}
      {removal.undoNotice ? <Alert type="success" showIcon closable title={removal.undoNotice} onClose={removal.dismissUndo} /> : null}
      {currentDetailError && canChange ? (
        <Alert type="warning" showIcon title="读取当前版本编辑令牌失败"
          action={<Button size="small" onClick={onRetryCurrentDetail}>重试读取</Button>} />
      ) : null}
    </div>
  )
}

function RemovalConfirmModal({ removal, isCurrentView, busy, errorMessage }: {
  removal: ReturnType<typeof useRemovalFlow>
  isCurrentView: boolean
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
      {removal.removalTarget ? <RemovalModalBody item={removal.removalTarget.item} isCurrentView={isCurrentView} /> : null}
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

export function InterfaceConfigWorkspace(props: InterfaceConfigWorkspaceProps) {
  const { projectId, requirementId, open, onClose, inspectorContainer, inspectorActionContainer } = props
  const workspace = useConfigWorkspace(props)
  const {
    state, slot, currentId, awaitingCurrent, isCurrentView, list, shownId, selected, seed,
    canChange, canGenerate, busy, localError, setLocalError, readError, generate, save, replay, viewKey,
  } = workspace
  const { current, candidate, candidates, candidateId, attempt, result, pending, error, running, latest, exact } = state
  const [pickerOpen, setPickerOpen] = useState(false)
  const [addedNotice, setAddedNotice] = useState<{ candidateId: string; count: number; derived: boolean }>()
  const [dismissedFailureId, setDismissedFailureId] = useState<string>()
  const [inspectListWhileRunningId, setInspectListWhileRunningId] = useState<string>()
  const currentDetail = useConfigCandidate(requirementId, isCurrentView ? shownId ?? undefined : undefined, open && Boolean(shownId) && canChange)
  const sourceDetail = isCurrentView ? currentDetail.data : selected
  const source = sourceDetail?.candidateId === shownId ? configSaveSource(sourceDetail) : undefined
  const candidateReady = useConfigCandidateReady(requirementId, shownId)
  const canMutate = canChange && !busy && !running && !readError
  const canRemove = canMutate && candidateReady && (!shownId || Boolean(source))
  const removal = useRemovalFlow({
    requirementId, list, shownId: shownId ?? undefined, viewKey, source, canRemove, save, replay, pending, error, setLocalError,
    reviewConfig: candidateReady ? (shownId ? sourceDetail?.interfaceConfig : list) : undefined,
  })
  const activityEntries = useAttemptActivityLog(attempt, running)
  const items = list?.items ?? []
  const autoCount = items.filter(item => item.source === 'automatic').length
  const manualCount = items.length - autoCount
  const warningMessages = attempt?.status === 'succeeded' ? formatAttemptWarnings(attempt.warnings) : []
  const visibleAddedNotice = addedNotice && addedNotice.candidateId === shownId ? addedNotice : undefined
  const showRunningPanel = running && inspectListWhileRunningId !== (attempt?.attemptId ?? 'active')
  const showFailedPanel = !running && attempt?.status === 'failed' && dismissedFailureId !== attempt.attemptId
  const zeroHitEmpty = Boolean((list && !items.length) || (!list && attempt?.status === 'empty'))

  function refresh() {
    if (awaitingCurrent) { void state.adoption.retry(); return }
    void (isCurrentView ? current.refetch() : candidate.refetch())
    if (isCurrentView && currentDetail.isEnabled) void currentDetail.refetch()
    void latest.refetch()
    if (exact.isEnabled) void exact.refetch()
  }

  async function handleAddInterfaces(interfaceIds: string[]) {
    const receipt = savedReceipt(await save({ addInterfaceIds: interfaceIds }))
    if (receipt) {
      setPickerOpen(false)
      if (attempt?.status === 'failed') setDismissedFailureId(attempt.attemptId)
      setAddedNotice({ candidateId: receipt.candidateId, count: interfaceIds.length, derived: receipt.kind === 'derive' })
    }
  }

  const others = candidates.data?.items.filter(item => item.candidateId !== currentId && item.candidateId !== candidateId) ?? []
  const latestCandidate = (result?.status === 'succeeded' ? result.candidateId : undefined) ?? undefined
  const hasLatestTile = Boolean(latestCandidate && !others.some(item => item.candidateId === latestCandidate) &&
    latestCandidate !== currentId && latestCandidate !== candidateId)
  const footer = (
    <StageActions workspace={workspace} running={running} readError={readError}
      onRetryRemoval={removal.retryId ? () => removal.requestRemoval(removal.retryId!) : undefined}
      canRetryRemoval={canRemove} replayRemoval={removal.replayRemoval} />
  )

  return (
    <>
      <GenerationArtifactFrame open={open} hideHeader={Boolean(inspectorContainer)} title={INTERFACE_CONFIG_LABEL} onCancel={onClose}
        className={`${chainStyles.scope} ${canvasStyles.scope} generation-chain-modal`}>
        <div className={`tp-surface ${configStyles.surface} flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden bg-(--srf-card)`}>
          <header className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-(--srf-divider) bg-(--srf-card) px-4 py-2.5">
            <div className="inline-flex flex-wrap items-center gap-1.5 text-xs tabular-nums text-(--srf-text-secondary)" aria-label="捕获接口统计">
              <span>自动捕获 <b className="font-semibold text-(--srf-text)">{autoCount}</b> 个关联接口</span>
              <span aria-hidden>·</span>
              <span>手动添加 <b className="font-semibold text-(--srf-text)">{manualCount}</b> 个</span>
              <span aria-hidden>·</span>
              <span>共 <b className="font-semibold text-(--srf-text)">{items.length}</b> 个已选接口</span>
              {isCurrentView && currentId ? <span className={configStyles.sourcePill} data-tone="ready">当前采用</span>
                : shownId ? <span className={configStyles.sourcePill} data-tone="accent">候选 {shownId.slice(0, 8)}</span>
                  : seed ? <span className={configStyles.sourcePill}>历史配置</span> : null}
            </div>
            <div className="flex shrink-0 flex-wrap items-center gap-2">
              <ActionButton operation="refresh" size="small" disabled={busy}
                loading={isCurrentView ? current.isFetching : candidate.isFetching} onClick={refresh} />
              {canChange ? (
                <Button type="primary" size="small" icon={<PlusOutlined aria-hidden />} disabled={!canMutate}
                  onClick={() => setPickerOpen(true)}>从接口库手动添加</Button>
              ) : null}
            </div>
          </header>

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
              <CaptureFailedPanel attempt={attempt} existingCount={items.length} canGenerate={canGenerate} canAdd={canMutate}
                busy={busy} onRetry={() => generate(attempt.attemptId)} onOpenLibrary={() => setPickerOpen(true)}
                onViewExisting={items.length ? () => setDismissedFailureId(attempt.attemptId) : undefined} />
            ) : !list || !items.length ? (
              <CaptureEmptyPanel zeroHit={zeroHitEmpty} canGenerate={canGenerate} canAdd={canMutate}
                unifiedEnabled={Boolean(slot?.capabilities?.unifiedEnabled)} matchEnabled={Boolean(slot?.capabilities?.matchEnabled)}
                busy={busy} onOpenLibrary={() => setPickerOpen(true)}
                onRematch={() => generate(attempt?.status === 'empty' ? attempt.attemptId : undefined)} />
            ) : (
              <InterfaceCaptureList key={`${shownId ?? 'root'}:${isCurrentView ? 'current' : 'candidate'}`}
                items={items} isCurrentView={isCurrentView} canRemove={canRemove}
                restoredId={removal.visibleUndoReceipt?.interfaceId} onRemove={removal.requestRemoval} />
            )}
        </div>
        {!inspectorActionContainer ? footer : null}
      </GenerationArtifactFrame>

      {open && inspectorContainer ? createPortal(
        <CandidateRail workspace={workspace} others={others} latestCandidate={latestCandidate} hasLatestTile={hasLatestTile} running={running} />,
        inspectorContainer,
      ) : null}
      {open && inspectorActionContainer ? createPortal(footer, inspectorActionContainer) : null}

      <InterfaceLibraryPickerModal open={pickerOpen} projectId={projectId} requirementId={requirementId}
        existingInterfaceIds={list?.interfaceIds ?? []} saving={busy} onCancel={() => setPickerOpen(false)} onConfirm={handleAddInterfaces} />
      <RemovalConfirmModal removal={removal} isCurrentView={isCurrentView} busy={busy} errorMessage={localError ?? error?.message} />
    </>
  )
}
