import { useState } from 'react'
import { copyText } from '@/shared/utils/value'
import type { UiRecordedCaseItem } from '../api/uiRecorded.contract'
import { isStepResultOk } from '../utils/uiRecorded'

export type UiRecordedStep = UiRecordedCaseItem['stepsJson'][number]
export type UiRecordedStepResult = NonNullable<UiRecordedCaseItem['replay']>['stepResults'][number]

export function StepMappingRow({
  order,
  step,
  result,
  fallbackError,
  highlighted,
  muted = false,
  onOpenReplay,
}: {
  order: number
  step?: UiRecordedStep
  result?: UiRecordedStepResult
  fallbackError?: string
  highlighted: boolean
  muted?: boolean
  onOpenReplay?: () => void
}) {
  const [copied, setCopied] = useState(false)
  const hasResult = Boolean(result)
  const isOk = isStepResultOk(result) && !fallbackError
  const inlineError = !isOk ? (result?.errorMessage || fallbackError || '').trim() : ''
  const locatorText = step?.locatorValue
    ? `${step.locatorType ? `${step.locatorType}: ` : ''}${step.locatorValue}`
    : step?.operationValue || step?.expectValue || ''

  const handleCopyError = async () => {
    if (!inlineError || !(await copyText(inlineError))) return
    setCopied(true)
    window.setTimeout(() => setCopied(false), 1500)
  }

  return (
    <div
      data-step-order={order}
      className={`grid grid-cols-[34px_8px_minmax(120px,1fr)_minmax(0,1fr)_auto_56px] items-center gap-x-2.5 gap-y-2 px-3 py-2 text-xs transition-colors max-lg:grid-cols-[32px_8px_minmax(0,1fr)_auto] ${
        highlighted
          ? 'bg-[var(--app-accent-surface)] shadow-[inset_2px_0_0_var(--app-accent)]'
          : !isOk
            ? 'bg-[color-mix(in_srgb,var(--ant-color-error)_6%,transparent)]'
            : muted
              ? 'bg-[var(--app-list-toolbar-bg)]/60 text-[var(--app-surface-text-muted)]'
              : 'hover:bg-[var(--app-surface-hover)]'
      }`}
    >
      <span className="font-mono text-[11px] text-[var(--app-surface-text-muted)]">#{order}</span>
      <span
        className={`h-1.5 w-1.5 rounded-full ${
          !hasResult && isOk
            ? 'bg-[var(--app-surface-border)]'
            : isOk
              ? 'bg-[var(--ant-color-success)]'
              : 'bg-[var(--ant-color-error)]'
        }`}
      />
      <span
        title={step?.stepName || step?.keyword}
        className={`truncate font-medium ${
          muted ? 'text-[var(--app-surface-text-muted)]' : 'text-[var(--app-surface-text)]'
        }`}
      >
        {step?.stepName || step?.keyword || `步骤 ${order}`}
      </span>
      <span
        title={locatorText || undefined}
        className="truncate font-mono text-[11px] text-[var(--app-accent)] opacity-85 max-lg:hidden"
      >
        {locatorText || '—'}
      </span>
      {step?.keyword ? (
        <span className="shrink-0 rounded-[4px] border border-[var(--app-surface-border)] bg-[var(--app-surface)] px-1.5 py-0.5 font-mono text-[10.5px] leading-none text-[var(--app-surface-text-muted)]">
          {step.keyword}
        </span>
      ) : (
        <span />
      )}
      <span
        className={`text-right font-mono text-[11px] tabular-nums max-lg:hidden ${
          !isOk ? 'text-[var(--ant-color-error)]' : 'text-[var(--app-surface-text-muted)]'
        }`}
      >
        {result?.durationMs != null ? `${result.durationMs} ms` : '—'}
      </span>
      {inlineError ? (
        <div className="col-span-full ml-[42px] flex flex-col gap-1.5 rounded-[6px] border border-[color-mix(in_srgb,var(--ant-color-error)_35%,transparent)] bg-[color-mix(in_srgb,var(--ant-color-error)_8%,transparent)] px-3 py-2 max-lg:ml-0">
          <div className="flex flex-wrap items-center justify-between gap-2 text-[11.5px]">
            <span className="font-semibold text-[var(--ant-color-error)]">独立回放失败</span>
            <div className="flex items-center gap-3">
              <button
                type="button"
                onClick={handleCopyError}
                className="cursor-pointer border-0 bg-transparent p-0 text-[11px] font-medium text-[var(--app-accent)] hover:underline"
              >
                {copied ? '已复制' : '复制日志'}
              </button>
              {onOpenReplay ? (
                <button
                  type="button"
                  onClick={onOpenReplay}
                  className="cursor-pointer border-0 bg-transparent p-0 text-[11px] font-medium text-[var(--app-accent)] hover:underline"
                >
                  查看回放证据 →
                </button>
              ) : null}
            </div>
          </div>
          <pre className="m-0 whitespace-pre-wrap break-all rounded-[4px] border border-[var(--app-surface-divider)] bg-[var(--app-surface)] px-2.5 py-1.5 font-mono text-[11px] leading-relaxed text-[var(--ant-color-error)]">
            {inlineError}
          </pre>
        </div>
      ) : null}
    </div>
  )
}
