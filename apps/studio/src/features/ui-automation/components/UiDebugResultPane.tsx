import { useEffect, useRef, useState } from 'react'
import type { useUiCaseDebug } from '../hooks/useUiCaseDebug'
import type { UiTestSuite } from '../types'
import { resolveUiReplayConfig, type UiStepSnapshot } from '../utils/detailRunView'
import { UiDebugRunStrip } from './UiDebugRunStrip'
import { UiDebugReplayStage } from './UiDebugReplayStage'
import { UiDebugSideInspector } from './UiDebugSideInspector'

export function UiDebugResultPane({ debug, suite, snapshots, canDebug, canExecute }: {
  debug: ReturnType<typeof useUiCaseDebug>
  suite?: UiTestSuite
  snapshots: UiStepSnapshot[]
  canDebug: boolean
  canExecute: boolean
}) {
  // The runId key resets both the selection and the one-time focus when a new run starts.
  const [activeSnapshotIdx, setActiveSnapshotIdx] = useState(0)
  const focusedFailure = useRef(false)
  const status = debug.currentRun?.status
  useEffect(() => {
    if (focusedFailure.current || (status !== 'failed' && status !== 'error')) return
    const index = snapshots.findIndex(step => step.status === 'failed' || step.status === 'error')
    if (index < 0) return
    focusedFailure.current = true
    setActiveSnapshotIdx(index)
  }, [status, snapshots])
  const safeSnapshotIdx = snapshots.length ? Math.min(activeSnapshotIdx, snapshots.length - 1) : 0
  const replayConfig = resolveUiReplayConfig(debug.currentRun, suite)

  return (
    <>
      <UiDebugRunStrip
        run={debug.currentRun}
        snapshots={snapshots}
        viewportText={replayConfig.viewportText}
        screenshotText={replayConfig.screenshotText}
        refreshing={debug.uiTestCaseRunQuery.isFetching}
        onRefresh={() => void debug.handleRefreshUiRunDetail()}
        canStop={canExecute}
      />
      <div className="grid min-h-0 flex-1 grid-cols-[minmax(0,1.65fr)_minmax(300px,1fr)] max-[1100px]:grid-cols-1 max-[1100px]:grid-rows-[minmax(320px,1.2fr)_minmax(220px,1fr)]">
        <div className="flex min-h-0 min-w-0 flex-col border-r border-[var(--srf-divider)] max-[1100px]:border-b max-[1100px]:border-r-0">
          <UiDebugReplayStage
            run={debug.currentRun}
            snapshots={snapshots}
            activeIndex={safeSnapshotIdx}
            onActiveIndexChange={setActiveSnapshotIdx}
            onStartDebug={debug.startDebug}
            canDebug={canDebug}
            debugging={debug.debugRunMutation.isPending}
          />
        </div>
        <UiDebugSideInspector
          run={debug.currentRun}
          snapshots={snapshots}
          activeIndex={safeSnapshotIdx}
          onSelectStepIndex={setActiveSnapshotIdx}
        />
      </div>
    </>
  )
}
