import type { UiRecordedCaseItem } from '../api/uiRecorded.contract'
import { canImportRecording, replayEvidence } from '../utils/uiRecorded'

const BLOCKING_CATEGORIES: Record<NonNullable<UiRecordedCaseItem['blockingCategory']>, string> = {
  auth: '登录认证',
  permission: '权限不足',
  captcha: '验证码',
  test_data: '测试数据',
  environment: '环境异常',
  locator_ambiguous: '定位不唯一',
  write_mode_required: '需要写权限',
  high_risk_action: '高危操作',
  replay_unavailable: '回放不可用',
  repair_exhausted: '修复次数已用尽',
}

export function RecordingImportNote({ item }: { item: UiRecordedCaseItem }) {
  const message = !canImportRecording(item)
    ? '不可导入'
    : item.status === 'suspected_defect'
      ? '所有步骤和定位器均已录制，可在采用后导入（当前环境断言未通过，已保留预期断言，以正式执行结果为准）'
      : '可在采用后导入'

  return <p className="m-0 mb-2 text-xs leading-relaxed text-[var(--app-surface-text-muted)]">{message}</p>
}

export function UiRecordedCaseStatusNote({
  item,
  statusLabel,
  onJumpToStep,
}: {
  item: UiRecordedCaseItem
  statusLabel: string
  onJumpToStep: (order: number) => void
}) {
  const { blockingCategory } = item
  const replay = replayEvidence(item)
  const replayFailed = replay?.status === 'failed' || replay?.status === 'error'
  const replayError = (replay?.errorMessage ?? '').trim()
  const rawBlockingReason = (item.blockingReason ?? '').trim()
  const isDuplicateReason = Boolean(
    rawBlockingReason &&
      replayError &&
      (rawBlockingReason === replayError || replayError.includes(rawBlockingReason)),
  )
  const distinctBlockingReason = isDuplicateReason ? '' : rawBlockingReason
  const failedStepOrder = replay?.failedStepOrder ?? null
  const hasInlineFailedStep = Boolean(
    failedStepOrder != null &&
      item.stepMapping.some(mapping => mapping.mappedStepOrders.includes(failedStepOrder)),
  )
  const mappedReasons = new Set(
    item.stepMapping.flatMap(mapping => mapping.expectationCoverage.map(entry => entry.reason.trim())),
  )
  const headerLimitations = item.limitations.filter(text => !mappedReasons.has(text.trim()))
  const fallbackReplayError = replayError && !hasInlineFailedStep ? replayError : ''

  if (
    !blockingCategory &&
    !distinctBlockingReason &&
    !fallbackReplayError &&
    headerLimitations.length === 0
  ) {
    return null
  }

  const noteTitle = blockingCategory
    ? BLOCKING_CATEGORIES[blockingCategory]
    : replayFailed && failedStepOrder != null
      ? `步骤 #${failedStepOrder} 失败`
      : statusLabel
  const noteDotClass =
    item.status === 'blocked' || replayFailed
      ? 'bg-[var(--ant-color-error)]'
      : 'bg-[var(--ant-color-warning)]'

  return (
    <div className="mb-2.5 flex flex-col gap-1.5 rounded-[8px] border border-[var(--app-surface-divider)] bg-[var(--app-surface)] px-3 py-2 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2.5">
        <div className="flex min-w-0 flex-1 items-baseline gap-2 text-[var(--app-surface-text-muted)]">
          <span className={`mt-1 h-1.5 w-1.5 shrink-0 self-start rounded-full ${noteDotClass}`} />
          <span className="min-w-0 leading-relaxed">
            <strong className="font-semibold text-[var(--app-surface-text)]">{noteTitle}</strong>
            {distinctBlockingReason ? ` — ${distinctBlockingReason}` : null}
          </span>
        </div>
        {hasInlineFailedStep && failedStepOrder != null ? (
          <button
            type="button"
            onClick={() => onJumpToStep(failedStepOrder)}
            className="shrink-0 cursor-pointer border-0 bg-transparent p-0 text-[11.5px] font-medium text-[var(--app-accent)] hover:underline"
          >
            查看失败步骤 #{failedStepOrder} ↓
          </button>
        ) : null}
      </div>

      {headerLimitations.length > 0 ? (
        <div className="pl-3.5 text-[11.5px] text-[var(--app-surface-text-muted)]">
          {headerLimitations.map((text, idx) => (
            <p key={idx} className="m-0">
              覆盖限制 · {text}
            </p>
          ))}
        </div>
      ) : null}

      {fallbackReplayError ? (
        <pre className="m-0 ml-3.5 whitespace-pre-wrap break-all rounded-[6px] border border-[color-mix(in_srgb,var(--ant-color-error)_32%,transparent)] bg-[color-mix(in_srgb,var(--ant-color-error)_8%,transparent)] px-2.5 py-1.5 font-mono text-[11px] leading-relaxed text-[var(--ant-color-error)]">
          {fallbackReplayError}
        </pre>
      ) : null}
    </div>
  )
}
