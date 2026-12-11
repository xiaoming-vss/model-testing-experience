import { ExclamationCircleOutlined, PlusOutlined, ReloadOutlined } from '@ant-design/icons'
import { Button, Spin, Tag } from 'antd'
import type { ReactNode } from 'react'
import type { InterfaceConfigAttempt } from '../api/interfaceConfig.api'
import { formatAttemptWarnings, type CaptureActivityEntry } from '../hooks/useCaptureActivity'
import styles from '../styles/interface-config-workspace.module.css'

export function CaptureRunningPanel({
  attempt, entries, existingCount, refreshing, onRefresh, onInspectList,
}: {
  attempt?: InterfaceConfigAttempt | null
  entries: CaptureActivityEntry[]
  existingCount: number
  refreshing: boolean
  onRefresh: () => void
  onInspectList?: () => void
}) {
  const queued = attempt?.status === 'queued'
  const statusLabel = queued ? '排队中' : '捕获中'
  const heading = queued ? '接口捕获任务已排队，等待 Worker 领取…' : '正在从关联接口库捕获需求接口…'

  return (
    <div className="flex min-h-[360px] flex-1 flex-col gap-3 bg-(--app-shell-bg) p-4" aria-label="接口捕获进度">
      <div className="overflow-hidden rounded-[12px] border border-(--srf-card-border) bg-(--srf-card)">
        <header className="flex flex-wrap items-center justify-between gap-2 border-b border-(--srf-card-border) bg-(--app-list-toolbar-bg) px-4 py-3">
          <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2">
            <span className={styles.pulseDot} aria-hidden />
            <strong className="text-[13px] font-semibold text-(--srf-text)">{heading}</strong>
            <Tag className="m-0" color="processing">{statusLabel}</Tag>
            {attempt?.attemptId ? (
              <span className="font-mono text-[11px] text-(--srf-text-muted)">#{attempt.attemptId.slice(0, 8)}</span>
            ) : null}
          </div>
          <div className="flex shrink-0 items-center gap-2">
            {existingCount > 0 && onInspectList ? (
              <Button size="small" onClick={onInspectList}>查看已有清单（{existingCount}）</Button>
            ) : null}
            <Button size="small" icon={<ReloadOutlined aria-hidden />} loading={refreshing} onClick={onRefresh}>
              刷新状态
            </Button>
          </div>
        </header>
        <div className={`${styles.logSurface} max-h-[300px] min-h-[180px] overflow-y-auto px-4 py-3`} role="log" aria-live="polite" aria-label="捕获尝试状态记录">
          {entries.map(entry => (
            <div key={entry.key} className="flex gap-2.5">
              <span className="shrink-0 text-(--srf-terminal-muted)">[{entry.time}]</span>
              <span className={
                entry.tone === 'ok' ? 'text-(--srf-terminal-accent)'
                  : entry.tone === 'error' ? 'text-(--srf-terminal-danger-text)'
                    : 'text-(--srf-terminal-info)'
              }>
                {entry.text}
              </span>
            </div>
          ))}
        </div>
        <div className="border-t border-(--srf-card-border) bg-(--app-list-toolbar-bg) px-4 py-2 text-[11px] text-(--srf-text-muted)">
          以上仅展示服务端尝试状态与警告的实时观测记录；完成后可在右侧阶段栏查看新候选。
        </div>
      </div>
    </div>
  )
}

export function CaptureFailedPanel({
  attempt, existingCount, canGenerate, canAdd, addDisabled = false, busy, onRetry, onOpenLibrary, onViewExisting,
}: {
  attempt: InterfaceConfigAttempt
  existingCount: number
  canGenerate: boolean
  canAdd: boolean
  addDisabled?: boolean
  busy: boolean
  onRetry: () => void
  onOpenLibrary: () => void
  onViewExisting?: () => void
}) {
  const warnings = formatAttemptWarnings(attempt.warnings)
  return (
    <div className="flex min-h-[360px] flex-1 items-center justify-center bg-(--app-shell-bg) p-6" aria-label="匹配失败状态">
      <div className="flex w-full max-w-[460px] flex-col items-center gap-2.5 rounded-[12px] border border-(--app-status-failed-border) bg-(--srf-card) p-6 text-center">
        <ExclamationCircleOutlined className="text-xl text-(--app-status-failed-text)" aria-hidden />
        <strong className="text-sm font-semibold text-(--srf-text)">自动捕获接口未完成</strong>
        <p className="m-0 text-xs leading-relaxed text-(--srf-text-secondary) [overflow-wrap:anywhere]">
          {attempt.errorMessage || '本次自动捕获未产出新结果，请重试匹配或直接从接口库手动添加。'}
        </p>
        {warnings.map(text => (
          <p key={text} className="m-0 text-[11.5px] leading-relaxed text-(--app-status-warning-text)">{text}</p>
        ))}
        <p className="m-0 text-[11.5px] text-(--srf-text-muted)">
          {existingCount > 0
            ? `当前视图仍保留 ${existingCount} 个已选接口，可一键重试捕获或直接查看清单。`
            : '可一键重试匹配，或直接从项目接口库手动添加。'}
        </p>
        <div className="mt-1.5 flex flex-wrap items-center justify-center gap-2">
          {canGenerate ? (
            <Button type="primary" size="small" icon={<ReloadOutlined aria-hidden />} disabled={busy} onClick={onRetry}>
              一键重试匹配
            </Button>
          ) : null}
          {canAdd ? (
            <Button size="small" icon={<PlusOutlined aria-hidden />} disabled={busy || addDisabled} onClick={onOpenLibrary}>
              从接口库手动添加
            </Button>
          ) : null}
          {existingCount > 0 && onViewExisting ? (
            <Button type="text" size="small" onClick={onViewExisting}>查看当前清单（{existingCount}）</Button>
          ) : null}
        </div>
      </div>
    </div>
  )
}

export function CaptureEmptyPanel({
  zeroHit, canGenerate, canAdd, addDisabled = false, unifiedEnabled, matchEnabled, busy, rematchDisabled = false, onOpenLibrary, onRematch,
}: {
  zeroHit: boolean
  canGenerate: boolean
  canAdd: boolean
  addDisabled?: boolean
  unifiedEnabled: boolean
  matchEnabled: boolean
  busy: boolean
  rematchDisabled?: boolean
  onOpenLibrary: () => void
  onRematch: () => void
}) {
  const title = zeroHit ? '本次自动捕获未命中关联接口（0 命中）' : '尚未配置需求接口'
  const description = zeroHit
    ? '当前已选接口清单为空，右侧阶段栏已禁用采用。可从项目接口库手动添加接口，或重新匹配。'
    : canGenerate
      ? '尚未自动捕获或添加接口。可点击「重新匹配」执行纯接口捕获，或从项目接口库手动添加。'
      : canAdd
        ? '自动捕获暂未启用或当前账号无执行权限；可直接从项目接口库手动添加接口。'
        : unifiedEnabled && matchEnabled
          ? '当前没有可用的接口配置。当前账号没有编辑或执行权限，无法在此新建配置。'
          : '当前没有可用的接口配置。自动捕获暂未启用，无法在此新建配置；请联系管理员开启。'

  return (
    <div className="flex min-h-[360px] flex-1 items-center justify-center bg-(--app-shell-bg) p-6" aria-label={zeroHit ? '零命中空态' : '空接口配置'}>
      <div className="flex w-full max-w-[460px] flex-col items-center gap-2.5 rounded-[12px] border border-dashed border-(--srf-card-border) bg-(--srf-card) p-6 text-center">
        <strong className="text-sm font-semibold text-(--srf-text)">{title}</strong>
        <p className="m-0 text-xs leading-relaxed text-(--srf-text-secondary)">{description}</p>
        {canAdd || canGenerate ? (
          <div className="mt-1.5 flex flex-wrap items-center justify-center gap-2">
            {canAdd ? (
              <Button type="primary" size="small" icon={<PlusOutlined aria-hidden />} disabled={busy || addDisabled} onClick={onOpenLibrary}>
                从接口库手动添加
              </Button>
            ) : null}
            {canGenerate ? (
              <Button size="small" type={canAdd ? 'default' : 'primary'} icon={<ReloadOutlined aria-hidden />} disabled={busy || rematchDisabled} onClick={onRematch}>
                重新匹配
              </Button>
            ) : null}
          </div>
        ) : null}
      </div>
    </div>
  )
}

export function CaptureStatusSurface({
  toolbarActions, notices, awaitingOrError, showRunningPanel, isLoading, showFailedPanel, attempt, activityEntries,
  existingCount, refreshingAttempt, canGenerate, canAdd, addDisabled, busy, zeroHitEmpty, unifiedEnabled, matchEnabled,
  rematchDisabled, onRefreshAttempt, onInspectList, onRetryFailed, onOpenPicker, onDismissFailure, onRematch,
}: {
  toolbarActions: ReactNode
  notices: ReactNode
  awaitingOrError: boolean
  showRunningPanel: boolean
  isLoading: boolean
  showFailedPanel: boolean
  attempt?: InterfaceConfigAttempt | null
  activityEntries: CaptureActivityEntry[]
  existingCount: number
  refreshingAttempt: boolean
  canGenerate: boolean
  canAdd: boolean
  addDisabled: boolean
  busy: boolean
  zeroHitEmpty: boolean
  unifiedEnabled: boolean
  matchEnabled: boolean
  rematchDisabled: boolean
  onRefreshAttempt: () => void
  onInspectList: () => void
  onRetryFailed: (attemptId: string) => void
  onOpenPicker: () => void
  onDismissFailure: (attemptId: string) => void
  onRematch: () => void
}) {
  return (
    <>
      <div
        role="toolbar"
        aria-label="接口清单操作"
        className="flex shrink-0 flex-wrap items-center justify-end gap-2 border-b border-(--srf-divider) bg-(--app-list-toolbar-bg) px-4 py-2"
      >
        {toolbarActions}
      </div>
      {notices}
      {awaitingOrError ? null
        : showRunningPanel ? (
          <CaptureRunningPanel attempt={attempt} entries={activityEntries} existingCount={existingCount}
            refreshing={refreshingAttempt} onRefresh={onRefreshAttempt}
            onInspectList={existingCount ? onInspectList : undefined} />
        ) : isLoading ? (
          <div className="flex min-h-[260px] flex-1 items-center justify-center"><Spin /></div>
        ) : showFailedPanel && attempt ? (
          <CaptureFailedPanel attempt={attempt} existingCount={existingCount} canGenerate={canGenerate}
            canAdd={canAdd} addDisabled={addDisabled} busy={busy}
            onRetry={() => onRetryFailed(attempt.attemptId)} onOpenLibrary={onOpenPicker}
            onViewExisting={existingCount ? () => onDismissFailure(attempt.attemptId) : undefined} />
        ) : (
          <CaptureEmptyPanel zeroHit={zeroHitEmpty} canGenerate={canGenerate} canAdd={canAdd} addDisabled={addDisabled}
            unifiedEnabled={unifiedEnabled} matchEnabled={matchEnabled} busy={busy} rematchDisabled={rematchDisabled}
            onOpenLibrary={onOpenPicker} onRematch={onRematch} />
        )}
    </>
  )
}
