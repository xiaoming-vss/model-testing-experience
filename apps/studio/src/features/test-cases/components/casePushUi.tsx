import { CheckOutlined } from '@ant-design/icons'
import { Typography } from 'antd'
import { Fragment } from 'react'
import type { ReactNode } from 'react'
import { cx } from '@/shared/utils/cx'
import type { CasePushPreviewItem } from '../types'
import type { Step } from '../utils/casePushModel'

const CHIP_TONE_CLASS = {
  new: 'tone-blue',
  update: 'tone-green',
  bind: 'tone-purple',
  warning: 'tone-amber',
  failed: 'tone-red',
  done: 'tone-green',
} as const
export type ChipTone = keyof typeof CHIP_TONE_CLASS | 'neutral'

export function StatusChip({ tone, children }: { tone: ChipTone; children: ReactNode }) {
  return <span className={cx(
    'inline-flex items-center rounded-[4px] border px-2 py-0.5 text-[12px] leading-[18px]',
    tone === 'neutral'
      ? 'border-[var(--srf-card-border)] bg-[var(--srf-chip)] text-[var(--srf-text-secondary)]'
      : cx(CHIP_TONE_CLASS[tone], 'border-[var(--srf-tone-border)] bg-[var(--srf-tone-bg)] text-[var(--srf-tone-text)]'),
  )}>{children}</span>
}

export function CaseTitle({ item }: { item: CasePushPreviewItem }) {
  return <div className="min-w-0">
    <Typography.Text className="block max-w-full text-[13px] leading-[20px]" ellipsis={{ tooltip: item.title }}>{item.title}</Typography.Text>
    <span className="mt-0.5 flex items-center gap-1.5 text-[11px] leading-[16px] text-[var(--srf-text-muted)]">
      <span className="rounded-[3px] bg-[var(--srf-chip)] px-1 font-mono text-[11px] text-[var(--srf-text-secondary)]">{item.caseId.slice(0, 8)}</span>
    </span>
  </div>
}

export function ChipRow({ children }: { children: ReactNode }) {
  return <div className="flex min-w-0 flex-wrap items-center gap-x-1.5 gap-y-1">{children}</div>
}

export function TargetChip({ label, children }: { label: string; children: ReactNode }) {
  return <span className="inline-flex items-center gap-1 rounded-[4px] border border-[var(--srf-card-border)] bg-[var(--srf-card)] px-2 py-0.5 text-[12px] leading-[18px] text-[var(--srf-text-secondary)]">
    <span className="text-[var(--srf-text-muted)]">{label}</span>
    {children}
  </span>
}

export function StepRail({ step, maxStep, busy, onSelect }: { step: Step; maxStep: Step; busy: boolean; onSelect: (step: Step) => void }) {
  const items: { value: Step; label: string }[] = [
    { value: 1, label: '选择目标' },
    { value: 2, label: '预览核对' },
    { value: 3, label: '推送结果' },
  ]
  return <nav aria-label="导入步骤" className="flex items-center gap-2.5 border-b border-[var(--srf-card-border)] px-6 pb-4 pt-1">
    {items.map((item, index) => {
      const active = item.value === step
      const done = item.value < step
      return <Fragment key={item.value}>
        {index > 0 && <span aria-hidden="true" className="h-px min-w-3 flex-1 bg-[var(--srf-card-border)]" />}
        <button
          type="button"
          disabled={busy || item.value > maxStep}
          aria-current={active ? 'step' : undefined}
          onClick={() => onSelect(item.value)}
          className={cx(
            'inline-flex items-center gap-2 border-0 bg-transparent p-0 text-[12px] disabled:cursor-default',
            active ? 'font-semibold leading-[18px] text-[var(--srf-text)]' : 'text-[var(--srf-text-secondary)] disabled:text-[var(--srf-text-muted)]',
          )}
        >
          <span className={cx(
            'grid h-[22px] w-[22px] flex-none place-items-center rounded-full border text-[12px] leading-none',
            active
              ? 'border-[var(--srf-accent)] bg-[var(--srf-accent)] text-white ring-4 ring-[var(--srf-accent-soft)]'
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
