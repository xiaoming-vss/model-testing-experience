import { CheckOutlined } from '@ant-design/icons'
import { Button, Typography } from 'antd'
import { Fragment } from 'react'
import type { ReactNode } from 'react'
import { cx } from '@/shared/utils/cx'
import type { CasePushPreviewItem } from '../types'
import { hasSameNameCandidates, type Step } from '../utils/casePushModel'
import { pushRailDotClass } from './casePushClasses'

export function CaseTitle({ item }: { item: CasePushPreviewItem }) {
  return <div className="min-w-0">
    <div className="flex min-w-0 items-center gap-2.5">
      <Typography.Text className="min-w-0 flex-1 text-[13px] leading-[20px]" ellipsis={{ tooltip: item.title }}>{item.title}</Typography.Text>
      {hasSameNameCandidates(item) && <span className="tone-amber inline-flex flex-none items-center gap-1 rounded-full border border-[var(--srf-tone-border)] bg-[var(--srf-tone-bg)] px-2 py-0.5 text-[12px] font-medium leading-[18px] text-[var(--srf-tone-text)]">
        <i className={pushRailDotClass} aria-hidden="true" />同名候选
      </span>}
    </div>
    <span className="mt-0.5 flex items-center gap-1.5 text-[12px] leading-[18px] text-[var(--srf-text-muted)]">
      <span className="rounded-[3px] bg-[var(--srf-chip)] px-1 font-mono text-[12px] text-[var(--srf-text-secondary)]">{item.caseId.slice(0, 8)}</span>
    </span>
  </div>
}

const ACTION_TONE_CLASS = {
  new: 'tone-blue',
  update: 'tone-purple',
  neutral: '',
  warning: 'tone-amber',
  failed: 'tone-red',
  done: 'tone-green',
}

/** 推送结果用状态点和文字表达，避免表格里堆一排彩色胶囊。 */
export function PushStatus({ tone, children }: { tone: keyof typeof ACTION_TONE_CLASS; children: ReactNode }) {
  return <span className={cx('inline-flex items-center gap-1.5 text-[12px] leading-[18px]', ACTION_TONE_CLASS[tone])}>
    <i className="h-1.5 w-1.5 flex-none rounded-full bg-[var(--srf-tone-text,var(--srf-text-muted))]" aria-hidden="true" />
    <span className="text-[var(--srf-text-secondary)]">{children}</span>
  </span>
}

export function PendingPushReview({ item, busy, onReview }: {
  item: CasePushPreviewItem
  busy: boolean
  onReview: (item: CasePushPreviewItem) => void
}) {
  return <div className="flex min-w-0 flex-col items-start gap-1">
    <PushStatus tone="warning">待核对</PushStatus>
    {item.operation?.errorMessage && <span className="text-xs leading-[18px] [overflow-wrap:anywhere] text-[var(--srf-text-secondary)]">{item.operation.errorMessage}</span>}
    <Button size="small" disabled={busy} onClick={() => onReview(item)}>核对结果</Button>
  </div>
}

export function StepRail({ step, maxStep, busy, onSelect }: { step: Step; maxStep: Step; busy: boolean; onSelect: (step: Step) => void }) {
  const items: { value: Step; label: string }[] = [
    { value: 1, label: '选择目标' },
    { value: 2, label: '预览核对' },
    { value: 3, label: '推送结果' },
  ]
  return <nav aria-label="导入步骤" className="flex shrink-0 items-center gap-2.5 border-b border-[var(--srf-card-border)] px-6 pb-3.5 pt-3 max-narrow-sm:px-4">
    {items.map((item, index) => {
      const active = item.value === step
      const done = item.value < step
      return <Fragment key={item.value}>
        {index > 0 && <span aria-hidden="true" className="mx-1 h-px min-w-3 flex-1 bg-[var(--srf-card-border)]" />}
        <button
          type="button"
          disabled={busy || item.value > maxStep}
          aria-label={item.label}
          aria-current={active ? 'step' : undefined}
          onClick={() => onSelect(item.value)}
          className={cx(
            'inline-flex items-center gap-2 border-0 bg-transparent p-0 text-[13px] disabled:cursor-default',
            active ? 'font-semibold leading-[20px] text-[var(--srf-text)]' : 'text-[var(--srf-text-secondary)] disabled:text-[var(--srf-text-muted)]',
          )}
        >
          <span className={cx(
            'grid h-[26px] w-[26px] flex-none place-items-center rounded-full border text-[12px] leading-none',
            active
              ? 'border-[var(--srf-accent)] bg-[var(--srf-accent)] text-[var(--srf-on-accent)] ring-4 ring-[var(--srf-accent-soft)]'
              : done
                ? 'border-[var(--srf-accent-border)] bg-[var(--srf-accent-soft)] text-[var(--srf-accent)]'
                : 'border-[var(--srf-card-border)] bg-[var(--srf-card)] text-[var(--srf-text-secondary)]',
          )}>{done ? <CheckOutlined /> : item.value}</span>
          <span className={cx(!active && 'max-narrow-sm:hidden')}>{item.label}</span>
        </button>
      </Fragment>
    })}
  </nav>
}
