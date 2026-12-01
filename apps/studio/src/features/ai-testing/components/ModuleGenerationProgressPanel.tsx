import { CloseCircleOutlined, DownOutlined, InfoCircleOutlined } from '@ant-design/icons'
import { useState } from 'react'
import type { ModuleGenerationProgress } from '../api/generationChain.api'
import { ModuleGenerationProgressLedger } from './ModuleGenerationProgressLedger'
import { ModuleGenerationProgressPhases } from './ModuleGenerationProgressPhases'
import { aggregateChip, aggregateStatusText, buildStagePhases, isPointsStage, summarizeModules } from './moduleGenerationProgress'
import { toneClassName } from './moduleGenerationProgressClasses'
import styles from '../styles/module-generation-progress.module.css'

export function ModuleGenerationProgressPanel({ progress }: { progress: ModuleGenerationProgress }) {
  const [open, setOpen] = useState(true)
  const points = isPointsStage(progress)
  const summary = summarizeModules(progress.modules)
  const phases = buildStagePhases(progress, summary, points)
  const chip = aggregateChip(progress)
  const statusText = aggregateStatusText(progress, points, summary.running)
  const note = progress.status === 'review_failed' || progress.status === 'failed' ? statusText : null
  const noteTone = progress.status === 'review_failed' ? 'warn' : 'bad'
  const NoteIcon = progress.status === 'review_failed' ? InfoCircleOutlined : CloseCircleOutlined

  return (
    <section className="min-w-0 flex-none border-b border-[var(--app-surface-divider)] p-4 text-[var(--app-text)]" aria-label={points ? '测试点分组进度' : '模块生成进度'}>
      <details open={open} onToggle={event => setOpen(event.currentTarget.open)}>
        <summary className="flex cursor-pointer list-none flex-wrap items-center gap-x-3 gap-y-1.5 leading-[1.6] focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-[var(--app-accent)] [&::-webkit-details-marker]:hidden">
          <strong className="text-[15px]">子 Agent 执行进度</strong>
          <span className={`${styles.chip} ${toneClassName(chip.tone)} inline-flex items-center gap-1.5 rounded-full border px-2 py-px text-[12px] leading-[18px]`}>
            <span aria-hidden className={styles.chipDot} />
            {chip.label}
          </span>
          <span className="text-[12px] tabular-nums text-[var(--app-surface-text-muted)]">{summary.completed}/{progress.modules.length} {points ? '组' : '个模块'}已完成</span>
          <DownOutlined aria-hidden className={`ms-auto text-[12px] text-[var(--app-surface-text-muted)] transition-transform duration-150 ${open ? 'rotate-180' : ''}`} />
        </summary>
        <div className="mt-3 flex flex-col gap-3">
          <ModuleGenerationProgressPhases phases={phases} />
          <ModuleGenerationProgressLedger modules={progress.modules} points={points} />
          {note ? (
            <div className={`${styles.note} ${toneClassName(noteTone)} flex items-start gap-2 rounded-md border px-3 py-2 text-[12px] leading-[1.55]`}>
              <NoteIcon aria-hidden className="mt-0.5 text-[13px]" />
              <span>{note}</span>
            </div>
          ) : null}
        </div>
      </details>
      <p role="status" aria-live="polite" className="sr-only">{statusText}</p>
    </section>
  )
}
