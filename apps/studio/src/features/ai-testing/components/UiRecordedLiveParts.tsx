import { CheckOutlined } from '@ant-design/icons'
import { Spin } from 'antd'
import { useEffect, useRef } from 'react'
import type {
  UiRecordedLiveBox,
  UiRecordedLiveFrame,
  UiRecordedLivePhaseName,
  UiRecordedLiveStep,
  UiRecordedLiveViewport,
} from '../api/uiRecordedLive.contract'
import type { LiveConnectionState } from '../hooks/useUiRecordedLiveStream'
import { LIVE_CONN_LABELS, liveStepIdentity } from '../utils/uiRecorded'

const PHASE_LABELS: Record<UiRecordedLivePhaseName, string> = {
  launching: '启动中',
  exploring: 'AI 探索录制',
  replaying: '独立回放验证',
  repairing: '自动修复',
  finishing: '汇总候选',
}

const PHASE_ORDER: Record<UiRecordedLivePhaseName, number> = {
  launching: 0,
  exploring: 1,
  replaying: 2,
  repairing: 2,
  finishing: 3,
}

const STEP_STATUS_META: Record<UiRecordedLiveStep['status'], { label: string; dotClass: string }> = {
  running: { label: '执行中', dotClass: 'bg-[var(--app-accent)]' },
  passed: { label: '通过', dotClass: 'bg-[var(--ant-color-success)]' },
  failed: { label: '失败', dotClass: 'bg-[var(--ant-color-error)]' },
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

function pointerStyle(box: UiRecordedLiveBox, viewport: UiRecordedLiveViewport) {
  return {
    left: `${clampPercent(((box.x + box.width * 0.54) / viewport.width) * 100)}%`,
    top: `${clampPercent(((box.y + box.height * 0.54) / viewport.height) * 100)}%`,
  }
}

export function LivePhaseTrack({
  phase,
  repairRound,
}: {
  phase: UiRecordedLivePhaseName
  repairRound: number
}) {
  const currentIdx = PHASE_ORDER[phase]
  const nodes = [
    { key: 'launching', label: PHASE_LABELS.launching },
    { key: 'exploring', label: PHASE_LABELS.exploring },
    {
      key: 'replaying',
      label:
        phase === 'repairing'
          ? `${PHASE_LABELS.repairing}${repairRound > 0 ? ` #${repairRound}` : ''}`
          : PHASE_LABELS.replaying,
    },
    { key: 'finishing', label: PHASE_LABELS.finishing },
  ]

  return (
    <ol aria-label="录制执行阶段" className="m-0 flex list-none items-center p-0">
      {nodes.map((node, idx) => {
        const isDone = idx < currentIdx
        const isCurrent = idx === currentIdx
        const isRepair = isCurrent && phase === 'repairing'
        const nodeToneClass = isDone
          ? 'border-[var(--ant-color-success)] bg-[color-mix(in_srgb,var(--ant-color-success)_12%,var(--app-surface))] text-[var(--ant-color-success)]'
          : isRepair
            ? 'border-[var(--ant-color-warning)] bg-[color-mix(in_srgb,var(--ant-color-warning)_14%,var(--app-surface))] text-[var(--ant-color-warning)]'
            : isCurrent
              ? 'border-[var(--app-accent-border)] bg-[var(--app-accent-surface)] text-[var(--app-accent)]'
              : 'border-dashed border-[var(--app-surface-border)] bg-[var(--app-surface)] text-[var(--app-surface-text-muted)]'
        const labelToneClass = isRepair
          ? 'font-semibold text-[var(--ant-color-warning)]'
          : isCurrent
            ? 'font-semibold text-[var(--app-surface-text)]'
            : isDone
              ? 'text-[var(--app-surface-text)]'
              : 'text-[var(--app-surface-text-muted)]'

        return (
          <li key={node.key} className="flex items-center">
            <span className="inline-flex items-center gap-1.5 whitespace-nowrap text-[11.5px]">
              <span
                className={`inline-flex h-[18px] w-[18px] shrink-0 items-center justify-center rounded-full border text-[10px] font-semibold ${nodeToneClass}`}
              >
                {isDone ? <CheckOutlined className="text-[9px]" /> : isCurrent ? '●' : idx + 1}
              </span>
              <span className={labelToneClass}>{node.label}</span>
            </span>
            {idx < nodes.length - 1 ? (
              <span
                aria-hidden="true"
                className={`mx-1.5 h-px w-4 shrink-0 ${
                  isDone
                    ? 'bg-[color-mix(in_srgb,var(--ant-color-success)_42%,var(--app-surface))]'
                    : 'bg-[var(--app-surface-divider)]'
                }`}
              />
            ) : null}
          </li>
        )
      })}
    </ol>
  )
}

export function LiveViewportStage({
  frame,
  showOverlay,
  step,
  phase,
  viewport,
  message,
  connection,
}: {
  frame: UiRecordedLiveFrame | null
  showOverlay: boolean
  step: UiRecordedLiveStep | null
  phase: UiRecordedLivePhaseName
  viewport: UiRecordedLiveViewport | null
  message?: string
  connection: LiveConnectionState
}) {
  const canDrawBox = Boolean(showOverlay && frame && step?.box && viewport && viewport.width > 0 && viewport.height > 0)
  const boxToneClass =
    step?.status === 'failed'
      ? 'border-[var(--ant-color-error)] bg-[color-mix(in_srgb,var(--ant-color-error)_12%,transparent)]'
      : step?.status === 'passed'
        ? 'border-[var(--ant-color-success)] bg-[color-mix(in_srgb,var(--ant-color-success)_10%,transparent)]'
        : 'border-[var(--app-accent)] bg-[color-mix(in_srgb,var(--app-accent)_14%,transparent)]'
  const badgeToneClass =
    step?.status === 'failed'
      ? 'bg-[var(--ant-color-error)] text-[var(--ant-color-white)]'
      : step?.status === 'passed'
        ? 'bg-[var(--ant-color-success)] text-[var(--ant-color-white)]'
        : 'bg-[var(--app-accent)] text-[var(--ant-color-white)]'
  const pointerLabel = phase === 'repairing' ? 'AI 修复中' : phase === 'replaying' ? '回放校验' : 'AI 操作中'

  if (!frame) {
    return (
      <div className="flex min-h-[280px] flex-1 flex-col items-center justify-center gap-3 bg-[var(--app-bg)] p-6 text-center">
        <Spin />
        <p className="m-0 text-sm text-[var(--app-surface-text)]">
          {message || '正在启动受控浏览器并等待首帧画面…'}
        </p>
        <p className="m-0 text-xs text-[var(--app-surface-text-muted)]">{LIVE_CONN_LABELS[connection]}</p>
      </div>
    )
  }

  // Size both the image and its coordinate system to the contained frame, excluding letterbox space.
  const aspectRatio = (frame.deviceWidth || frame.width) / (frame.deviceHeight || frame.height)
  return (
    <div className="flex min-h-0 flex-1 items-center justify-center overflow-hidden bg-[var(--app-bg)] p-3 [container-type:size]">
      <div
        className="relative overflow-hidden rounded-[8px] ring-1 ring-[var(--app-surface-border)]"
        style={{ aspectRatio, width: `min(100cqw, calc(100cqh * ${aspectRatio}))` }}
      >
        <img
          src={`data:${frame.mime};base64,${frame.data}`}
          alt="实时浏览器画面"
          className="block h-full w-full select-none object-contain"
        />
        {canDrawBox && step?.box && viewport ? (
          <div aria-label="当前定位高亮框" className="pointer-events-none absolute inset-0">
            <div
              className={`absolute rounded-[5px] border-2 transition-colors ${boxToneClass}`}
              style={overlayStyle(step.box, viewport)}
            >
              <span
                className={`absolute -top-6 left-0 max-w-[260px] truncate rounded px-1.5 py-0.5 text-[11px] leading-tight font-medium shadow-sm ${badgeToneClass}`}
              >
                #{step.stepOrder} {step.keyword}
                {step.stepName ? ` · ${step.stepName}` : ''}
              </span>
              {step.status === 'running' &&
              (step.keyword === 'click' || step.keyword === 'dblclick' || step.keyword === 'hover') ? (
                <span
                  aria-hidden="true"
                  className="absolute top-1/2 left-1/2 h-3.5 w-3.5 -translate-x-1/2 -translate-y-1/2 animate-ping rounded-full bg-[var(--app-accent)]"
                />
              ) : null}
            </div>
            <div
              aria-hidden="true"
              className="absolute"
              style={pointerStyle(step.box, viewport)}
            >
              <svg
                width="18"
                height="18"
                viewBox="0 0 24 24"
                className="drop-shadow-sm"
                fill="var(--app-accent)"
                stroke="var(--ant-color-white)"
                strokeWidth="1.8"
              >
                <path d="M4 3l7.2 17.5 2.6-6.2 6.2-2.6L4 3z" />
              </svg>
              <span
                className={`absolute top-3 left-3.5 rounded px-1.5 py-0.5 text-[10px] leading-tight font-semibold whitespace-nowrap ${badgeToneClass}`}
              >
                {pointerLabel}
              </span>
            </div>
          </div>
        ) : null}
      </div>
    </div>
  )
}

export function LiveStepRail({
  steps,
  inspectedStep,
  pinnedKey,
  onTogglePin,
}: {
  steps: UiRecordedLiveStep[]
  inspectedStep: UiRecordedLiveStep | null
  pinnedKey: string | null
  onTogglePin: (key: string) => void
}) {
  const listRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (pinnedKey) return
    const el = listRef.current
    if (el) el.scrollTop = el.scrollHeight
  }, [steps.length, pinnedKey])

  const inspectedKey = inspectedStep ? liveStepIdentity(inspectedStep) : null

  return (
    <aside
      aria-label="实时操作步骤"
      className="flex min-h-[200px] w-[286px] shrink-0 flex-col overflow-hidden border-l border-[var(--app-surface-divider)] bg-[var(--app-surface)] max-lg:w-full max-lg:border-t max-lg:border-l-0"
    >
      <div className="flex h-8 shrink-0 items-center justify-between border-b border-[var(--app-surface-divider)] px-3 text-[11.5px] font-semibold text-[var(--app-surface-text-muted)]">
        <span>实时操作流</span>
        <span className="font-normal">{steps.length} 步</span>
      </div>
      <div ref={listRef} className="min-h-0 flex-1 overflow-auto">
        {steps.length === 0 ? (
          <p className="m-0 px-3 py-6 text-center text-xs text-[var(--app-surface-text-muted)]">
            等待浏览器执行首个步骤…
          </p>
        ) : (
          <ol className="m-0 flex list-none flex-col p-0">
            {steps.map((step, index) => {
              const key = liveStepIdentity(step)
              const meta = STEP_STATUS_META[step.status]
              const isSelected = inspectedKey === key
              const showDetail = isSelected || step.status === 'failed'
              return (
                <li key={`${key}:${index}`} className="border-b border-[var(--app-list-row-border)]">
                  <button
                    type="button"
                    aria-pressed={isSelected}
                    onClick={() => onTogglePin(key)}
                    className={`flex w-full cursor-pointer flex-col gap-1 border-0 px-3 py-2.5 text-left transition-colors ${
                      step.status === 'failed'
                        ? 'bg-[color-mix(in_srgb,var(--ant-color-error)_10%,transparent)]'
                        : isSelected
                          ? 'bg-[var(--app-accent-surface)]'
                          : 'bg-transparent hover:bg-[var(--app-surface-hover)]'
                    }`}
                  >
                    <div className="flex w-full items-center gap-1.5">
                      <span
                        aria-hidden="true"
                        className={`h-1.5 w-1.5 shrink-0 rounded-full ${meta.dotClass} ${
                          step.status === 'running' ? 'animate-pulse' : ''
                        }`}
                      />
                      <span className="shrink-0 text-[11px]">{meta.label}</span>
                      <span className="shrink-0 font-mono text-[11px] text-[var(--app-surface-text-muted)]">
                        #{step.stepOrder}
                      </span>
                      <span className="min-w-0 flex-1 truncate text-xs font-medium text-[var(--app-surface-text)]">
                        {step.stepName || step.keyword}
                      </span>
                      {step.durationMs != null ? (
                        <span className="shrink-0 font-mono text-[10.5px] text-[var(--app-surface-text-muted)]">
                          {step.durationMs} ms
                        </span>
                      ) : null}
                    </div>
                    <div className="flex items-center gap-1.5 pl-3 text-[11px] text-[var(--app-surface-text-muted)]">
                      <span className="font-mono">{step.keyword}</span>
                      <span>·</span>
                      <span>{step.phase === 'replaying' ? '独立回放' : 'AI 探索'}</span>
                    </div>
                    {showDetail && (step.locatorValue || step.displayValue || step.errorMessage) ? (
                      <div className="mt-1 ml-3 flex flex-col gap-0.5 rounded-[6px] border border-[var(--app-surface-border)] bg-[var(--app-surface)] px-2 py-1.5 text-[11px]">
                        {step.locatorValue ? (
                          <code className="break-all font-mono text-[var(--app-accent)]">
                            {step.locatorType}: {step.locatorValue}
                          </code>
                        ) : null}
                        {step.displayValue ? (
                          <span className="break-all font-mono text-[var(--app-surface-text)]">
                            值: {step.masked ? '••••' : step.displayValue}
                          </span>
                        ) : null}
                        {step.errorMessage ? (
                          <span className="break-words text-[var(--ant-color-error)]">{step.errorMessage}</span>
                        ) : null}
                      </div>
                    ) : null}
                  </button>
                </li>
              )
            })}
          </ol>
        )}
      </div>
    </aside>
  )
}
