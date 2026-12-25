import { Tooltip } from 'antd'
import { RunWaitingReason } from '@/domain/runs/RunWaitingReason'
import { runStatusMeta } from '@/domain/runs/status'
import { StopRunButton } from '@/domain/runs/StopRunButton'
import type { UiTestCaseRun } from '@/services/api'
import { ActionButton } from '@/shared/components/ActionButton'
import { StoredFileDownload } from '@/shared/components/files/StoredFile'
import { runCardChipClass } from '@/shared/components/RunCard'
import { getUiRunTone, type UiStepSnapshot } from '../utils/detailRunView'

export type UiDebugRunStripProps = {
  run: UiTestCaseRun | null
  snapshots: UiStepSnapshot[]
  viewportText: string
  screenshotText: string
  refreshing: boolean
  onRefresh: () => void
  canStop?: boolean
}

const groupClass = 'flex min-w-0 flex-wrap items-center gap-2'

export function UiDebugRunStrip({
  run, snapshots, viewportText, screenshotText, refreshing, onRefresh, canStop,
}: UiDebugRunStripProps) {
  const passed = snapshots.filter(step => step.status === 'success').length
  const status = runStatusMeta(run?.status)

  return <div className="flex flex-none flex-wrap items-center justify-between gap-2 border-b border-[var(--srf-divider)] bg-[var(--srf-hover)] px-4 py-2 text-xs">
    <div className={groupClass}>
      {run ? <>
        <span className={`tp-tone-tag tone-${getUiRunTone(run.status)}`}>
          {status.tone === 'success' ? '通过' : status.label}
          {snapshots.length ? ` · ${passed}/${snapshots.length} 步` : null}
        </span>
        <RunWaitingReason status={run.status} />
        {typeof run.durationMs === 'number' ? <span className={runCardChipClass}>{run.durationMs} ms</span> : null}
        {run.runId ? <span className={`${runCardChipClass} max-w-48 truncate`} title={run.runId}>{run.runId}</span> : null}
      </> : <>
        <span className="tp-tone-tag tone-slate">尚未运行</span>
        <span className="text-[var(--srf-text-secondary)]">点击右上角「独立调试运行」开始执行</span>
      </>}
    </div>
    <div className={groupClass}>
      <span className={runCardChipClass}>{viewportText}</span>
      <Tooltip title="截图策略"><span className={runCardChipClass}>{screenshotText}</span></Tooltip>
      {run ? <>
        <ActionButton operation="refresh" type="text" size="small" loading={refreshing} onClick={onRefresh}>刷新</ActionButton>
        {canStop ? <StopRunButton kind="ui-case" runId={run.runId} status={run.status} /> : null}
        {run.tracePath ? <StoredFileDownload path={run.tracePath} label="Trace" /> : null}
      </> : null}
    </div>
  </div>
}
