import { CopyOutlined } from '@ant-design/icons'
import { Button, Empty, Tooltip } from 'antd'
import { useMemo, useState, type ReactNode } from 'react'
import type { UiTestCaseRun } from '@/services/api'
import { StoredFileDownload } from '@/shared/components/files/StoredFile'
import { buildUiRunLogLines, type UiRunLogLevel, type UiRunLogLine, type UiStepSnapshot } from '../utils/detailRunView'
import { prettyPrintValue } from '../utils/uiTestCaseEditor'
import { UiRunTestDataFiles } from './UiRunTestDataFiles'

export type UiDebugSideInspectorProps = {
  run: UiTestCaseRun | null
  snapshots: UiStepSnapshot[]
  activeIndex: number
  onSelectStepIndex: (index: number) => void
}

const tabs = [['logs', '执行日志'], ['vars', '运行变量'], ['snapshot', '运行快照']] as const
const filters = ['全部', 'info', 'wait', 'assert', 'error'] as const
const levelClass: Record<UiRunLogLevel, string> = {
  info: 'text-[var(--srf-accent)]',
  wait: 'tone-amber text-[var(--srf-tone-text)]',
  assert: 'tone-purple text-[var(--srf-tone-text)]',
  error: 'text-[var(--srf-danger)]',
  done: 'tone-green text-[var(--srf-tone-text)]',
}

async function copyLines(lines: UiRunLogLine[]) {
  const text = lines.map(line => [`[${line.level}]`, line.time, line.command, line.result].filter(Boolean).join(' ')).join('\n')
  try {
    await navigator.clipboard.writeText(text)
  } catch {
    // 非安全上下文可能没有剪贴板权限，仍可手动选择日志。
  }
}

type StepRowProps = {
  index?: number
  active: boolean
  onSelect: (index: number) => void
  children: ReactNode
}

function StepRow({ index, active, onSelect, children }: StepRowProps) {
  const base = 'block w-full rounded border-l-2 px-2 py-1 text-left font-mono text-xs leading-5 [overflow-wrap:anywhere]'
  if (index === undefined) return <div className={`${base} border-transparent`}>{children}</div>
  const state = active ? 'border-[var(--srf-accent)] bg-[var(--srf-accent-soft)]' : 'border-transparent hover:bg-[var(--srf-hover)]'
  return <button type="button" aria-current={active ? 'step' : undefined}
    className={`${base} cursor-pointer ${state}`} onClick={() => onSelect(index)}>
    {children}
  </button>
}

function Logs({ lines, snapshots, activeIndex, onSelectStepIndex }: Omit<UiDebugSideInspectorProps, 'run'> & { lines: UiRunLogLine[] }) {
  const indices = useMemo(() => new Map(snapshots.map((step, i) => [`log-${step.key}`, i])), [snapshots])
  return <div role="log" aria-label="执行日志">
    {!lines.length ? <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="还没有可显示的日志" /> : null}
    {lines.map(line => {
      const index = indices.get(line.key)
      return <StepRow key={line.key} index={index} active={index === activeIndex} onSelect={onSelectStepIndex}>
        <strong className={levelClass[line.level]}>[{line.level}]</strong>{' '}
        {line.time ? <span className="text-[var(--srf-text-muted)]">{line.time} </span> : null}
        {line.command} {line.result}
      </StepRow>
    })}
  </div>
}

function Variables({ run, snapshots, activeIndex, onSelectStepIndex }: UiDebugSideInspectorProps) {
  const activeOrderNo = snapshots[activeIndex]?.orderNo ?? activeIndex + 1
  const indices = new Map(snapshots.map((step, i) => [step.orderNo ?? i + 1, i]))
  const groups = [
    { title: '使用变量', rows: (run?.usedVariables ?? []).map(item => ({
      ...item, display: item.secret ? '********' : item.value ?? '',
    })) },
    { title: '写回变量', rows: (run?.variableWrites ?? []).map(item => ({
      ...item, display: `${item.created ? '新建' : item.previousValue ?? '-'} → ${item.value ?? ''}`,
    })) },
  ].filter(group => group.rows.length)

  return <section aria-label="运行变量详情" className="space-y-3">
    {!groups.length ? <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="本次运行没有变量记录" /> : null}
    {groups.map(group => <div key={group.title}>
      <strong className="px-2 text-xs text-[var(--srf-text-secondary)]">{group.title}</strong>
      {group.rows.map((item, i) => <StepRow key={i} index={item.orderNo == null ? undefined : indices.get(item.orderNo)}
        active={item.orderNo === activeOrderNo} onSelect={onSelectStepIndex}>
        <span className="grid grid-cols-[auto_1fr_1.6fr] gap-2">
          <span className="text-[var(--srf-text-muted)]">#{item.orderNo ?? '-'}</span>
          <span>{item.name ?? '-'}</span>
          <span>{item.display}</span>
        </span>
      </StepRow>)}
    </div>)}
  </section>
}

function Snapshot({ run }: Pick<UiDebugSideInspectorProps, 'run'>) {
  const suite = run?.snapshot?.suite
  if (!run?.testDataFiles?.length && suite == null && !run?.tracePath) {
    return <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="本次运行没有快照数据" />
  }
  return <div className="space-y-2">
    <UiRunTestDataFiles files={run?.testDataFiles} />
    {suite != null ? <pre className="overflow-auto rounded bg-[var(--srf-hover)] p-2 text-xs">{prettyPrintValue(suite)}</pre> : null}
    {run?.tracePath ? <StoredFileDownload path={run.tracePath} label="下载 Trace" /> : null}
  </div>
}

export function UiDebugSideInspector(props: UiDebugSideInspectorProps) {
  const { run } = props
  const [tab, setTab] = useState<typeof tabs[number][0]>('logs')
  const [level, setLevel] = useState<typeof filters[number]>('全部')
  const lines = useMemo(() => buildUiRunLogLines(run), [run])
  const visible = level === '全部' ? lines : lines.filter(line => line.level === level || line.level === 'done')
  const used = run?.usedVariables?.length ?? 0
  const writes = run?.variableWrites?.length ?? 0

  return <div className="flex min-h-0 min-w-0 flex-1 flex-col bg-[var(--srf-card)]">
    <div className="flex flex-none flex-wrap items-center justify-between gap-2 border-b border-[var(--srf-divider)] px-3 py-1.5">
      <div role="tablist" aria-label="调试检查器" className="flex flex-wrap items-center">
        {tabs.map(([key, label]) => <button key={key} type="button" role="tab" aria-selected={tab === key}
          className={tab === key ? 'tp-chip active' : 'tp-chip'} onClick={() => setTab(key)}>
          {label}
          {key === 'vars' && (used || writes) ? <span className="rounded-full bg-[var(--srf-chip)] px-1.5 tabular-nums">{used}/{writes}</span> : null}
        </button>)}
      </div>
      {tab === 'logs' ? <div className="flex flex-wrap items-center">
        {filters.map(filter => <button key={filter} type="button" aria-pressed={level === filter}
          className={level === filter ? 'tp-chip active' : 'tp-chip'} onClick={() => setLevel(filter)}>{filter}</button>)}
        <Tooltip title="复制执行日志">
          <Button type="text" size="small" aria-label="复制执行日志" icon={<CopyOutlined />}
            disabled={!visible.length} onClick={() => copyLines(visible)} />
        </Tooltip>
      </div> : null}
    </div>
    <div key={tab} className="min-h-0 flex-1 overflow-y-auto p-2.5 text-[var(--srf-text)]">
      {tab === 'logs' ? <Logs {...props} lines={visible} /> : null}
      {tab === 'vars' ? <Variables {...props} /> : null}
      {tab === 'snapshot' ? <Snapshot run={run} /> : null}
    </div>
  </div>
}
