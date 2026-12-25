import { EyeInvisibleOutlined, EyeOutlined, PauseCircleOutlined, PlayCircleOutlined } from '@ant-design/icons'
import { Button, Spin, Tag } from 'antd'
import { useEffect, useRef, useState } from 'react'
import type {
  UiRecordedLiveBox,
  UiRecordedLiveFrame,
  UiRecordedLivePhaseName,
  UiRecordedLiveStep,
  UiRecordedLiveViewport,
} from '../api/uiRecordedLive.contract'
import { useUiRecordedLiveStream, type LiveConnectionState } from '../hooks/useUiRecordedLiveStream'

const PHASE_LABELS: Record<UiRecordedLivePhaseName, { text: string; color: string }> = {
  launching: { text: '启动中', color: 'default' },
  exploring: { text: 'AI 探索录制', color: 'processing' },
  replaying: { text: '独立回放验证', color: 'cyan' },
  repairing: { text: '自动修复', color: 'warning' },
  finishing: { text: '汇总候选', color: 'success' },
}

const CONN_LABELS: Record<LiveConnectionState, string> = {
  connecting: '正在连接实时画面…',
  live: '实时监控中',
  reconnecting: '画面重连中…',
  unavailable: '实时画面暂不可用（任务仍在后台运行）',
  completed: '本次运行已完成',
}

const STEP_STATUS_META: Record<UiRecordedLiveStep['status'], { label: string; color: string }> = {
  running: { label: '执行中', color: 'processing' },
  passed: { label: '通过', color: 'success' },
  failed: { label: '失败', color: 'error' },
}

function clampPercent(value: number): number {
  return Math.max(0, Math.min(100, value))
}

function overlayStyle(box: UiRecordedLiveBox, viewport: UiRecordedLiveViewport) {
  return {
    left: `${clampPercent((box.x / viewport.width) * 100)}%`,
    top: `${clampPercent((box.y / viewport.height) * 100)}%`,
    width: `${Math.max(clampPercent((box.width / viewport.width) * 100), 0.8)}%`,
    height: `${Math.max(clampPercent((box.height / viewport.height) * 100), 0.8)}%`,
  }
}

function LiveViewportStage({
  frame,
  showOverlay,
  activeStep,
  viewport,
  message,
  connection,
}: {
  frame: UiRecordedLiveFrame | null
  showOverlay: boolean
  activeStep: UiRecordedLiveStep | null
  viewport: UiRecordedLiveViewport | null
  message?: string
  connection: LiveConnectionState
}) {
  const canDrawBox = Boolean(showOverlay && frame && activeStep?.box && viewport && viewport.width > 0 && viewport.height > 0)
  const boxToneClass =
    activeStep?.status === 'failed'
      ? 'border-[var(--ant-color-error)] bg-[color-mix(in_srgb,var(--ant-color-error)_12%,transparent)]'
      : activeStep?.status === 'passed'
        ? 'border-[var(--ant-color-success)] bg-[color-mix(in_srgb,var(--ant-color-success)_10%,transparent)]'
        : 'border-[var(--app-accent)] bg-[color-mix(in_srgb,var(--app-accent)_14%,transparent)]'
  const badgeToneClass =
    activeStep?.status === 'failed'
      ? 'bg-[var(--ant-color-error)] text-[var(--ant-color-white)]'
      : activeStep?.status === 'passed'
        ? 'bg-[var(--ant-color-success)] text-[var(--ant-color-white)]'
        : 'bg-[var(--app-accent)] text-[var(--ant-color-white)]'

  if (!frame) {
    return (
      <div className="flex min-h-[280px] flex-col items-center justify-center gap-3 rounded-[8px] border border-[var(--app-surface-divider)] bg-[var(--app-list-toolbar-bg)] p-6 text-center">
        <Spin />
        <p className="m-0 text-sm text-[var(--app-surface-text)]">
          {message || '正在启动受控浏览器并等待首帧画面…'}
        </p>
        <p className="m-0 text-xs text-[var(--app-surface-text-muted)]">{CONN_LABELS[connection]}</p>
      </div>
    )
  }

  return (
    <div className="flex min-h-[280px] flex-col items-center justify-center overflow-hidden rounded-[8px] border border-[var(--app-surface-divider)] bg-[var(--app-list-toolbar-bg)] p-2">
      <div
        className="relative w-full max-w-full overflow-hidden rounded-[6px] border border-[var(--app-surface-border)]"
        style={{ aspectRatio: `${frame.deviceWidth} / ${frame.deviceHeight}` }}
      >
        <img
          src={`data:${frame.mime};base64,${frame.data}`}
          alt="实时浏览器画面"
          className="block h-full w-full select-none object-contain"
        />
        {canDrawBox && activeStep?.box && viewport ? (
          <div aria-label="当前定位高亮框" className="pointer-events-none absolute inset-0">
            <div
              className={`absolute rounded-[4px] border-2 transition-all duration-150 ${boxToneClass}`}
              style={overlayStyle(activeStep.box, viewport)}
            >
              <span
                className={`absolute -top-6 left-0 max-w-[260px] truncate rounded px-1.5 py-0.5 text-[11px] leading-tight font-medium shadow-sm ${badgeToneClass}`}
              >
                #{activeStep.stepOrder} {activeStep.keyword}
                {activeStep.stepName ? ` · ${activeStep.stepName}` : ''}
              </span>
              {activeStep.status === 'running' &&
              (activeStep.keyword === 'click' || activeStep.keyword === 'dblclick') ? (
                <span
                  aria-hidden="true"
                  className="absolute top-1/2 left-1/2 h-3 w-3 -translate-x-1/2 -translate-y-1/2 animate-ping rounded-full bg-[var(--app-accent)]"
                />
              ) : null}
            </div>
          </div>
        ) : null}
        {showOverlay && activeStep ? (
          <div className="pointer-events-none absolute right-2 bottom-2 left-2 flex flex-wrap items-center gap-2 rounded-[6px] border border-[var(--app-surface-border)] bg-[var(--app-surface)]/90 px-2.5 py-1.5 text-xs shadow-sm backdrop-blur-xs">
            <Tag color={STEP_STATUS_META[activeStep.status].color} className="m-0">
              {STEP_STATUS_META[activeStep.status].label}
            </Tag>
            <span className="font-medium text-[var(--app-surface-text)]">
              #{activeStep.stepOrder} {activeStep.stepName || activeStep.keyword}
            </span>
            {activeStep.locatorValue ? (
              <code className="max-w-[260px] truncate text-[11px] text-[var(--app-surface-text-muted)]">
                {activeStep.locatorType}: {activeStep.locatorValue}
              </code>
            ) : null}
            {activeStep.displayValue ? (
              <span className="max-w-[180px] truncate text-[11px] text-[var(--app-surface-text-muted)]">
                值: {activeStep.masked ? '••••' : activeStep.displayValue}
              </span>
            ) : null}
            {activeStep.errorMessage ? (
              <span className="truncate text-[11px] text-[var(--ant-color-error)]">{activeStep.errorMessage}</span>
            ) : null}
          </div>
        ) : null}
      </div>
    </div>
  )
}

function LiveStepTimeline({
  steps,
  activeStep,
}: {
  steps: UiRecordedLiveStep[]
  activeStep: UiRecordedLiveStep | null
}) {
  const listRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const el = listRef.current
    if (el) el.scrollTop = el.scrollHeight
  }, [steps.length])

  return (
    <aside
      aria-label="实时操作步骤"
      className="flex min-h-[220px] flex-col overflow-hidden rounded-[8px] border border-[var(--app-surface-divider)] bg-[var(--app-surface)]"
    >
      <div className="flex items-center justify-between border-b border-[var(--app-surface-divider)] px-3 py-2 text-xs font-semibold text-[var(--app-surface-text)]">
        <span>实时操作流</span>
        <span className="font-normal text-[var(--app-surface-text-muted)]">{steps.length} 步</span>
      </div>
      <div ref={listRef} className="min-h-0 flex-1 overflow-auto p-2">
        {steps.length === 0 ? (
          <p className="m-0 p-3 text-center text-xs text-[var(--app-surface-text-muted)]">
            等待浏览器执行首个步骤…
          </p>
        ) : (
          <ol className="m-0 flex list-none flex-col gap-1.5 p-0">
            {steps.map((step, index) => {
              const prevPhase = index > 0 ? steps[index - 1].phase : null
              const meta = STEP_STATUS_META[step.status]
              const isCurrent =
                activeStep?.phase === step.phase &&
                activeStep?.functionCaseId === step.functionCaseId &&
                (activeStep?.repairRound ?? 0) === (step.repairRound ?? 0) &&
                activeStep?.stepOrder === step.stepOrder
              return (
                <li key={`${step.phase}:${step.functionCaseId}:${step.repairRound ?? 0}:${step.stepOrder}:${index}`}>
                  {prevPhase !== step.phase ? (
                    <div className="my-1 text-[11px] font-medium text-[var(--app-surface-text-muted)]">
                      {step.phase === 'replaying' ? '独立回放阶段' : 'AI 探索录制阶段'}
                    </div>
                  ) : null}
                  <div
                    className={`rounded-[6px] border px-2.5 py-2 text-xs ${
                      isCurrent
                        ? 'border-[var(--app-accent)] bg-[var(--app-surface-hover)]'
                        : 'border-[var(--app-surface-divider)] bg-[var(--app-surface)]'
                    }`}
                  >
                    <div className="grid grid-cols-[auto_minmax(0,1fr)_auto] items-center gap-1.5">
                      <span className="font-mono text-[11px] text-[var(--app-surface-text-muted)]">
                        #{step.stepOrder}
                      </span>
                      <span className="min-w-0 flex-1 truncate font-medium text-[var(--app-surface-text)]">
                        {step.stepName || step.keyword}
                      </span>
                      <Tag color={meta.color} className="m-0 text-[11px]">
                        {meta.label}
                      </Tag>
                    </div>
                    <div className="mt-1 flex flex-wrap items-center gap-2 text-[11px] text-[var(--app-surface-text-muted)]">
                      <span>{step.keyword}</span>
                      {step.locatorValue ? (
                        <span className="max-w-[170px] truncate" title={step.locatorValue}>
                          {step.locatorType}: {step.locatorValue}
                        </span>
                      ) : null}
                      {step.durationMs != null ? <span className="ml-auto">{step.durationMs} ms</span> : null}
                    </div>
                    {step.errorMessage ? (
                      <p className="mt-1 mb-0 break-words text-[11px] text-[var(--ant-color-error)]">
                        {step.errorMessage}
                      </p>
                    ) : null}
                  </div>
                </li>
              )
            })}
          </ol>
        )}
      </div>
    </aside>
  )
}

export function UiRecordedLiveMonitor({
  requirementId,
  attemptId,
  onCompleted,
}: {
  requirementId: string
  attemptId: string
  onCompleted?: () => void
}) {
  const [showOverlay, setShowOverlay] = useState(true)
  const [paused, setPaused] = useState(false)
  const { connection, snapshot, frame, activeStep } = useUiRecordedLiveStream({
    requirementId,
    attemptId,
    enabled: Boolean(requirementId && attemptId),
    paused,
    onCompleted,
  })
  const phaseMeta = PHASE_LABELS[snapshot?.phase ?? 'launching']
  const viewport: UiRecordedLiveViewport | null =
    activeStep?.viewport ??
    snapshot?.viewport ??
    (frame ? { width: frame.deviceWidth, height: frame.deviceHeight } : null)

  return (
    <section
      aria-label="录制式生成实时监控"
      className="flex min-h-0 flex-1 flex-col gap-3 rounded-[10px] border border-[var(--app-surface-border)] bg-[var(--app-surface)] p-3"
    >
      <header className="flex flex-wrap items-center gap-2 border-b border-[var(--app-surface-divider)] pb-2.5">
        <Tag color={phaseMeta.color}>{phaseMeta.text}</Tag>
        {snapshot && snapshot.totalCases > 0 ? (
          <span className="text-xs font-medium text-[var(--app-surface-text)]">
            用例 {Math.max(1, snapshot.caseIndex)}/{snapshot.totalCases}
            {snapshot.functionCaseTitle ? ` · ${snapshot.functionCaseTitle}` : ''}
          </span>
        ) : null}
        {snapshot?.repairRound ? <Tag color="warning">修复第 {snapshot.repairRound} 轮</Tag> : null}
        <span className="truncate text-xs text-[var(--app-surface-text-muted)]" title={snapshot?.currentUrl}>
          {snapshot?.currentUrl || snapshot?.message || CONN_LABELS[connection]}
        </span>
        <div className="ml-auto flex items-center gap-2">
          <span className="text-xs text-[var(--app-surface-text-muted)]">{CONN_LABELS[connection]}</span>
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
        </div>
      </header>
      <div className="grid min-h-0 flex-1 grid-cols-[minmax(0,1fr)_320px] gap-3 max-lg:grid-cols-1">
        <LiveViewportStage
          frame={frame}
          showOverlay={showOverlay}
          activeStep={activeStep}
          viewport={viewport}
          message={snapshot?.message}
          connection={connection}
        />
        <LiveStepTimeline steps={snapshot?.steps ?? []} activeStep={activeStep} />
      </div>
    </section>
  )
}
