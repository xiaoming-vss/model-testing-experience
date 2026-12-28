import {
  EyeInvisibleOutlined,
  EyeOutlined,
  GlobalOutlined,
  PauseCircleOutlined,
  PlayCircleOutlined,
  UnorderedListOutlined,
} from '@ant-design/icons'
import { Button } from 'antd'
import { useState } from 'react'
import type { UiRecordedLivePhaseName, UiRecordedLiveViewport } from '../api/uiRecordedLive.contract'
import { useUiRecordedLiveStream } from '../hooks/useUiRecordedLiveStream'
import { LIVE_CONN_LABELS, liveStepIdentity } from '../utils/uiRecorded'
import { LivePhaseTrack, LiveStepRail, LiveViewportStage } from './UiRecordedLiveParts'

export function UiRecordedLiveMonitor({
  requirementId,
  attemptId,
  edgeToEdge = false,
  onCompleted,
}: {
  requirementId: string
  attemptId: string
  edgeToEdge?: boolean
  onCompleted?: () => void
}) {
  const [showOverlay, setShowOverlay] = useState(true)
  const [paused, setPaused] = useState(false)
  const [railOpen, setRailOpen] = useState(true)
  const [pinnedKey, setPinnedKey] = useState<string | null>(null)
  const { connection, snapshot, frame, activeStep } = useUiRecordedLiveStream({
    requirementId,
    attemptId,
    enabled: Boolean(requirementId && attemptId),
    paused,
    onCompleted,
  })
  const phase: UiRecordedLivePhaseName = snapshot?.phase ?? 'launching'
  const steps = snapshot?.steps ?? []
  const pinnedStep = pinnedKey ? steps.find(item => liveStepIdentity(item) === pinnedKey) ?? null : null
  const inspectedStep = pinnedStep ?? activeStep
  const viewport: UiRecordedLiveViewport | null =
    activeStep?.viewport ??
    snapshot?.viewport ??
    (frame ? { width: frame.deviceWidth, height: frame.deviceHeight } : null)
  const connDotClass = paused
    ? 'bg-[var(--ant-color-warning)]'
    : connection === 'live'
      ? 'bg-[var(--ant-color-success)] animate-pulse'
      : connection === 'unavailable'
        ? 'bg-[var(--ant-color-error)]'
        : 'bg-[var(--app-accent)] animate-pulse'

  return (
    <section
      aria-label="录制式生成实时监控"
      className={`flex min-h-0 flex-1 flex-col overflow-hidden bg-[var(--app-surface)] ${
        edgeToEdge ? '' : 'rounded-[12px] border border-[var(--app-surface-border)]'
      }`}
    >
      <header className="flex flex-wrap items-center gap-2.5 border-b border-[var(--app-surface-divider)] bg-[var(--app-list-toolbar-bg)] px-3.5 py-2">
        <LivePhaseTrack phase={phase} repairRound={snapshot?.repairRound ?? 0} />
        {snapshot && snapshot.totalCases > 0 ? (
          <>
            <span aria-hidden="true" className="h-4 w-px bg-[var(--app-surface-divider)]" />
            <span
              className="max-w-[340px] truncate text-xs font-medium text-[var(--app-surface-text)]"
              title={snapshot.functionCaseTitle}
            >
              用例 {Math.max(1, snapshot.caseIndex)}/{snapshot.totalCases}
              {snapshot.functionCaseTitle ? ` · ${snapshot.functionCaseTitle}` : ''}
            </span>
          </>
        ) : null}
        <div className="ml-auto flex flex-wrap items-center gap-1.5">
          <Button
            size="small"
            icon={showOverlay ? <EyeOutlined /> : <EyeInvisibleOutlined />}
            onClick={() => setShowOverlay(v => !v)}
          >
            {showOverlay ? '隐藏叠加层' : '显示叠加层'}
          </Button>
          <Button
            size="small"
            icon={paused ? <PlayCircleOutlined /> : <PauseCircleOutlined />}
            onClick={() => setPaused(v => !v)}
          >
            {paused ? '恢复画面' : '暂停画面'}
          </Button>
          <Button
            size="small"
            type={railOpen ? 'primary' : 'default'}
            ghost={railOpen}
            icon={<UnorderedListOutlined />}
            onClick={() => setRailOpen(v => !v)}
          >
            步骤 ({steps.length})
          </Button>
        </div>
      </header>

      <div className="flex min-h-0 flex-1 overflow-hidden max-lg:flex-col">
        <div className="flex min-h-0 min-w-0 flex-1 flex-col bg-[var(--app-surface)]">
          <div className="flex h-8 shrink-0 items-center gap-2 border-b border-[var(--app-surface-divider)] bg-[var(--app-surface)] px-3.5 text-[11.5px] text-[var(--app-surface-text-muted)]">
            <span className={`h-1.5 w-1.5 shrink-0 rounded-full ${connDotClass}`} />
            <span className="shrink-0">{paused ? '画面已暂停' : LIVE_CONN_LABELS[connection]}</span>
            <span aria-hidden="true" className="opacity-40">|</span>
            <GlobalOutlined className="shrink-0 text-[11px]" />
            <span
              className="min-w-0 max-w-[340px] truncate font-mono text-[11px]"
              title={snapshot?.currentUrl || snapshot?.message}
            >
              {snapshot?.currentUrl || snapshot?.message || '等待页面导航…'}
            </span>
            {activeStep ? (
              <span className="ml-auto flex min-w-0 items-center gap-2 truncate text-[var(--app-surface-text)]">
                <span className="truncate font-medium">
                  #{activeStep.stepOrder} {activeStep.stepName || activeStep.keyword}
                </span>
                {!railOpen && activeStep.displayValue ? (
                  <span className="shrink-0 text-[11px] text-[var(--app-surface-text-muted)]">
                    值: {activeStep.masked ? '••••' : activeStep.displayValue}
                  </span>
                ) : null}
              </span>
            ) : null}
            {viewport ? (
              <span className="shrink-0 font-mono text-[10.5px]">
                {viewport.width}×{viewport.height}
              </span>
            ) : null}
          </div>
          <LiveViewportStage
            frame={frame}
            showOverlay={showOverlay}
            step={activeStep}
            phase={phase}
            viewport={viewport}
            message={snapshot?.message}
            connection={connection}
          />
        </div>

        {railOpen ? (
          <LiveStepRail
            steps={steps}
            inspectedStep={inspectedStep}
            pinnedKey={pinnedKey}
            onTogglePin={key => setPinnedKey(prev => (prev === key ? null : key))}
          />
        ) : null}
      </div>
    </section>
  )
}
