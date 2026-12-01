import { CheckCircleOutlined, ClockCircleOutlined, CloseCircleOutlined, LoadingOutlined, PauseCircleOutlined } from '@ant-design/icons'
import { Fragment, useId, useLayoutEffect, useRef, useState } from 'react'
import type { ModuleAgentProgress } from '../api/generationChain.api'
import { moduleStatusLabels, moduleTone, splitModuleTitle } from './moduleGenerationProgress'
import { toneClassName } from './moduleGenerationProgressClasses'
import styles from '../styles/module-generation-progress.module.css'

export function ModuleProgressRow({ module, points }: { module: ModuleAgentProgress; points: boolean }) {
  const { name, scope } = splitModuleTitle(module.module, points)
  const status = module.status
  const pill = status === 'running' || status === 'repairing' || status === 'failed'
  const StatusIcon = status === 'running' || status === 'repairing' ? LoadingOutlined
    : status === 'completed' ? CheckCircleOutlined
      : status === 'failed' ? CloseCircleOutlined
        : status === 'canceled' ? PauseCircleOutlined : ClockCircleOutlined
  const attempt = status === 'repairing' ? ` ${module.repairAttempt}/2` : ''
  const count = points ? module.pointCount ?? 0 : module.caseCount
  const elapsed = module.elapsedMs > 0 && status !== 'queued' ? Math.ceil(module.elapsedMs / 1000) : null

  return (
    <li className="module-generation-row grid grid-cols-[minmax(0,1fr)_124px_96px_64px] items-start gap-x-3 border-b border-[var(--app-list-row-border)] py-2.5 last:border-b-0 max-narrow-sm:grid-cols-[minmax(0,1fr)_auto] max-narrow-sm:gap-y-1">
      <div className="min-w-0">
        <span className="block text-[14px] font-semibold leading-[1.5] text-[var(--app-surface-text)]">{name}</span>
        {scope ? <ModuleScope text={scope} /> : null}
      </div>
      <div className="max-narrow-sm:col-start-2 max-narrow-sm:row-start-1 max-narrow-sm:justify-self-end">
        <span className={`${styles.statusText} ${toneClassName(moduleTone(status))} inline-flex items-center gap-1.5 text-[12px] leading-[17px] ${pill ? `${styles.pill} rounded-full border px-2 py-px` : ''}`}>
          <StatusIcon aria-hidden className="text-[13px]" />
          <span className="tabular-nums">{moduleStatusLabels[status]}{attempt}</span>
        </span>
      </div>
      <div className="text-[13px] tabular-nums text-[var(--app-surface-text)] max-narrow-sm:col-start-1 max-narrow-sm:row-start-2">
        <span className="sr-only max-narrow-sm:not-sr-only max-narrow-sm:me-1">{points ? '测试点（初稿）' : '用例（初稿）'}</span>
        {status === 'completed' ? (
          <><span className="font-medium">{count}</span> <span className="text-[12px] text-[var(--app-surface-text-muted)]">{points ? '个' : '条'}</span></>
        ) : <span className="text-[var(--app-surface-text-muted)]">—</span>}
      </div>
      <div className="text-end text-[12px] tabular-nums text-[var(--app-surface-text-muted)] max-narrow-sm:col-start-2 max-narrow-sm:row-start-2">
        <span className="sr-only max-narrow-sm:not-sr-only max-narrow-sm:me-1">耗时</span>
        {elapsed === null ? <span>—</span> : <><span className="text-[13px] text-[var(--app-surface-text)]">{elapsed}</span> <span>秒</span></>}
      </div>
    </li>
  )
}

function ModuleScope({ text }: { text: string }) {
  const id = useId()
  const contentRef = useRef<HTMLParagraphElement>(null)
  const [expanded, setExpanded] = useState(false)
  const [clampable, setClampable] = useState(false)
  useLayoutEffect(() => {
    const content = contentRef.current
    if (!content || expanded) return
    const measure = () => setClampable(content.scrollHeight > content.clientHeight + 1)
    measure()
    if (typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(measure)
    observer.observe(content)
    return () => observer.disconnect()
  }, [expanded, text])
  const topics = text.split('、').filter(Boolean)
  return (
    <div className="mt-1">
      <p
        id={id}
        ref={contentRef}
        title={topics.join(' · ')}
        className={`m-0 text-[13px] leading-[1.6] text-[var(--app-text-subtle)] [overflow-wrap:anywhere] ${expanded ? '' : 'line-clamp-2'}`}
      >
        {topics.map((topic, index) => (
          <Fragment key={`${index}-${topic}`}>
            {index > 0 ? ' ·\u00a0' : null}
            {topic}
          </Fragment>
        ))}
      </p>
      {clampable || expanded ? (
        <button
          type="button"
          aria-controls={id}
          aria-expanded={expanded}
          onClick={() => setExpanded(value => !value)}
          className="mt-1 text-[12px] font-medium text-[var(--app-accent)] hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--app-accent)]"
        >
          {expanded ? '收起' : '展开全部'}
        </button>
      ) : null}
    </div>
  )
}
