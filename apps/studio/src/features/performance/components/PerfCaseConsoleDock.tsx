import { HistoryOutlined, UpOutlined } from '@ant-design/icons'
import { Button, Tag } from 'antd'
import type { usePerfCaseRuns } from '../hooks/usePerfCaseRuns'
import { PERF_STATUS_LABELS, perfStatusColor } from '../utils/perf'
import { perfDockMainClass, perfDockTitleClass } from '../utils/perfRunView'
import { PerfCaseRunConsole } from './PerfCaseRunConsole'

type Props = {
  caseId: string
  canExecute: boolean
  caseRuns: ReturnType<typeof usePerfCaseRuns>
}

export function PerfCaseConsoleDock({ caseId, canExecute, caseRuns }: Props) {
  if (!caseRuns.consoleRunId) return null

  const run = caseRuns.consoleRunQuery.data ?? null

  if (!caseRuns.consoleOpen) {
    return (
      <div className="flex flex-none items-center justify-between gap-2 border-t border-[var(--srf-divider)] bg-[var(--srf-card)] px-4 py-2 text-xs">
        <div className={perfDockMainClass}>
          <span className={perfDockTitleClass}>单用例运行结果</span>
          {run ? <Tag color={perfStatusColor(run.status)}>{PERF_STATUS_LABELS[run.status]}</Tag> : null}
          <span className="truncate font-mono text-[11px] text-app-surface-text-muted">
            {caseRuns.consoleRunId}
          </span>
        </div>
        <div className="flex items-center gap-1.5">
          <Button size="small" icon={<HistoryOutlined />} onClick={() => caseRuns.openHistory(caseId)}>
            历史记录{caseRuns.activeHistoryTotal > 0 ? ` (${caseRuns.activeHistoryTotal})` : ''}
          </Button>
          <Button
            size="small"
            type="link"
            icon={<UpOutlined />}
            onClick={() => caseRuns.setConsoleOpen(true)}
          >
            展开控制台
          </Button>
        </div>
      </div>
    )
  }

  return (
    <>
      <div
        className={`group flex h-3 flex-none cursor-row-resize items-center gap-1.5 border-y border-[var(--srf-divider)] bg-[var(--srf-card)] px-4${caseRuns.isResizingConsole ? ' resizing' : ''}`}
        role="separator"
        aria-orientation="horizontal"
        aria-label="调整用例编辑区与单用例运行结果的高度"
        onPointerDown={caseRuns.handleSplitterPointerDown}
      >
        <span className={`h-px flex-auto ${caseRuns.isResizingConsole ? 'bg-[var(--srf-accent)]' : 'bg-[var(--srf-card-border)] group-hover:bg-[var(--srf-accent)]'}`} />
        <span className="text-[10px] leading-none text-[var(--srf-text-muted)]">⋯</span>
      </div>
      <div className="flex flex-none flex-col overflow-hidden" style={{ height: caseRuns.consoleHeight }}>
        <PerfCaseRunConsole
          run={run}
          loading={caseRuns.consoleRunQuery.isLoading}
          error={caseRuns.consoleRunQuery.error}
          refreshing={caseRuns.consoleRunQuery.isFetching}
          stopping={caseRuns.stopMutation.isPending}
          canStop={canExecute}
          totalHistoryCount={caseRuns.activeHistoryTotal}
          isViewingHistory={caseRuns.isViewingHistory}
          tab={caseRuns.consoleTab}
          onTabChange={caseRuns.setConsoleTab}
          onBackToLatest={caseRuns.backToLatest}
          onOpenHistory={() => caseRuns.openHistory(caseId)}
          onRefresh={() => void caseRuns.consoleRunQuery.refetch()}
          onStop={() => caseRuns.stopMutation.mutate(caseRuns.consoleRunId)}
          onCollapse={() => caseRuns.setConsoleOpen(false)}
        />
      </div>
    </>
  )
}
