import { InfoCircleOutlined, ThunderboltOutlined } from '@ant-design/icons'
import { Button, Tooltip } from 'antd'
import type { ReactNode } from 'react'
import { generationTooltipText } from './candidateMeta'

export type DockGenerateConfig = {
  trialAvailable: boolean
  loading: boolean
  disabled: boolean
  run: () => void
  label?: string
  inlineLabel?: string
  compactLabel?: string
  tooltip?: string
}

export function DockHintBar({ text, tooltip }: {
  text: string
  tooltip: ReactNode
}) {
  return (
    <div className="gc-candidate-dock-head">
      <span className="gc-candidate-dock-hint-text">{text}</span>
      <Tooltip title={tooltip}>
        <button type="button" className="gc-candidate-dock-info" aria-label="操作说明">
          <InfoCircleOutlined aria-hidden />
        </button>
      </Tooltip>
    </div>
  )
}

export function DockGenerateInlineAction({
  label = '另生成版本',
  tooltip,
  loading = false,
  disabled = false,
  onClick,
}: {
  label?: string
  tooltip: string
  loading?: boolean
  disabled?: boolean
  onClick: () => void
}) {
  return (
    <Tooltip title={tooltip}>
      <span className="flex-none">
        <Button
          type="text"
          size="small"
          className="gc-candidate-dock-inline-action"
          icon={<ThunderboltOutlined aria-hidden />}
          loading={loading}
          disabled={disabled}
          onClick={onClick}
        >
          {label}
        </Button>
      </span>
    </Tooltip>
  )
}

export function DockCompactGenerateButton({ generate }: { generate: DockGenerateConfig }) {
  const compactLabel = generate.compactLabel ?? '新版本'
  return (
    <Tooltip title={generate.tooltip ?? generationTooltipText(generate.trialAvailable)}>
      <span className="flex-none">
        <Button
          className="gc-candidate-compact-gen"
          icon={<ThunderboltOutlined aria-hidden />}
          loading={generate.loading}
          disabled={generate.disabled}
          aria-label={generate.label ?? '生成新版本'}
          onClick={generate.run}
        >
          {compactLabel}
        </Button>
      </span>
    </Tooltip>
  )
}

export function CandidateGenerateDock({
  tooltip,
  loading = false,
  disabled = false,
  disabledReason,
  label = '生成新版本',
  onRun,
  extra,
}: {
  tooltip: ReactNode
  loading?: boolean
  disabled?: boolean
  disabledReason?: string
  label?: string
  onRun: () => void
  extra?: ReactNode
}) {
  return (
    <section className="gc-candidate-dock" aria-label={label}>
      <DockHintBar text="结果先进入候选，采用后用于下游" tooltip={tooltip} />
      <Tooltip title={disabled ? disabledReason : undefined}>
        <span className="block w-full">
          <Button
            className="gc-candidate-primary"
            block
            icon={<ThunderboltOutlined aria-hidden />}
            loading={loading}
            disabled={disabled}
            onClick={onRun}
          >
            {label}
          </Button>
        </span>
      </Tooltip>
      {extra}
    </section>
  )
}
