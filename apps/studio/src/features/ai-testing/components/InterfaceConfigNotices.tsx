import { CopyOutlined, FileAddOutlined, HistoryOutlined } from '@ant-design/icons'
import { Alert, Button, Modal } from 'antd'
import { ApiError } from '@/shared/api/request'
import { MethodBadge } from '@/shared/components/MethodBadge'
import { configErrorLabel } from '../hooks/useInterfaceConfig'
import type { useConfigWorkspace } from '../hooks/useConfigWorkspace'
import type { RemovalReview, useRemovalFlow } from '../hooks/useInterfaceConfigAside'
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

export function CaptureNotices({
  workspace, running, showRunningPanel, onShowRunning, warningMessages, visibleAddedNotice, onDismissAdded,
  removal, currentDetailError, canChange, onRetryCurrentDetail, onOpenLegacyMatch, showInlineAmbiguous,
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
  onOpenLegacyMatch: (options?: { runId?: string; expectedConfirmationId?: string }) => void
  showInlineAmbiguous: boolean
}) {
  const {
    state, slot, seed, list, awaitingCurrent, isCurrentView, continuation, recovery, readError,
    canWrite, hasWritePermission, legacyMatchActive, busy, copyLegacySource, createEmptyCandidate,
  } = workspace
  const { legacyMatchRunId } = state
  const showReadOnlyNotice = Boolean(slot && !canWrite && !showInlineAmbiguous && list?.items.length)
  const seedActionDisabled = busy || running || Boolean(readError)

  return (
    <div className="shrink-0 space-y-2 border-b border-(--srf-card-border) bg-(--app-shell-bg) px-4 py-2 empty:hidden">
      {running && !showRunningPanel ? (
        <Alert type="info" showIcon title="后台正在执行接口捕获…"
          action={<Button size="small" onClick={onShowRunning}>查看捕获进度</Button>} />
      ) : null}
      {legacyMatchActive ? (
        <Alert type="info" showIcon
          title="存在在途历史接口匹配任务，自动捕获暂不可用，请等待任务完成"
          action={legacyMatchRunId ? (
            <Button size="small" onClick={() => onOpenLegacyMatch({ runId: legacyMatchRunId })}>查看在途旧匹配</Button>
          ) : undefined} />
      ) : legacyMatchRunId ? (
        <Alert type="info" showIcon
          title="检测到未确认的历史场景匹配记录（只读）"
          action={<Button size="small" onClick={() => onOpenLegacyMatch({ runId: legacyMatchRunId })}>查看历史匹配</Button>} />
      ) : null}
      {showReadOnlyNotice ? (
        <Alert type="info" showIcon
          title={hasWritePermission
            ? '统一接口配置写入已关闭，当前为只读视图；可继续查看已采用版本、历史来源与既有提取记录。'
            : '当前账号仅有只读权限，无法修改接口配置或发起自动捕获。'} />
      ) : null}
      {isCurrentView && seed && !awaitingCurrent && !readError ? (
        <Alert type="info" showIcon
          title={seed.kind === 'confirmed_match'
            ? `当前预览历史匹配确认（确认 ${seed.confirmationId} · 任务 ${seed.taskId}，共 ${seed.interfaceCount} 个接口）`
            : `当前预览历史手工配置（任务 ${seed.taskId}，共 ${seed.interfaceCount} 个接口）`}
          description={canWrite
            ? '历史来源仅作只读预览，不会改写原记录。可显式复制为新候选、从空新建清单，或直接从接口库添加/移出接口。'
            : '当前为只读预览，不会改写原历史记录。'}
          action={
    <div className={configStyles.itemHead}>
      {seed.kind === 'confirmed_match' ? (
                <Button size="small" icon={<HistoryOutlined aria-hidden />}
                  onClick={() => onOpenLegacyMatch({
                    runId: seed.runId?.trim() || undefined,
                    expectedConfirmationId: seed.confirmationId?.trim() || undefined,
                  })}>
                  查看历史匹配
                </Button>
              ) : null}
              {canWrite ? (
                <>
                  <Button size="small" icon={<FileAddOutlined aria-hidden />} disabled={seedActionDisabled}
                    onClick={() => void createEmptyCandidate()}>
                    从空新建清单
                  </Button>
                  <Button type="primary" size="small" icon={<CopyOutlined aria-hidden />} disabled={seedActionDisabled}
                    onClick={() => void copyLegacySource(seed)}>
                    复制为新候选
                  </Button>
                </>
              ) : null}
            </div>
          } />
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

export function RemovalConfirmModal({ removal, busy, errorMessage }: {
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
