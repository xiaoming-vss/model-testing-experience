import { useEffect, useMemo, useState } from 'react'
import type { UseQueryResult } from '@tanstack/react-query'
import { HistoryOutlined, StopOutlined } from '@ant-design/icons'
import { Alert, Button, Descriptions, Empty, Modal, Segmented, Tag, Typography } from 'antd'
import { ActionButton } from '@/shared/components/ActionButton'
import { useViewMotion } from '@/shared/ui/useViewMotion'
import { cx } from '@/shared/utils/cx'
import styles from '@/shared/styles/run-view.module.css'
import {
  runIdMonoClass,
  runReportContentClass,
  runReportContentInnerClass,
  runReportHeadActionsClass,
  runReportHeadClass,
  runReportHeadMainClass,
  runReportLayoutClass,
  runReportListClass,
  runReportMetaClass,
  runReportScrollClass,
  runReportStaticClass,
  runReportSummaryFailedClass,
  runReportSummaryGridClass,
  runReportSummaryItemClass,
  runReportSummarySkippedClass,
  runReportSummarySuccessClass,
  runReportTitleClass,
  runResultAlertClass,
} from '@/shared/utils/surfaceClasses'
import { formatTime, getErrorMessage } from '@/utils/format'
import type { PerfSuiteRun } from '../types'
import {
  PERF_OUTCOME_LABELS,
  PERF_STATUS_LABELS,
  formatPerfDuration,
  formatPerfMetric,
  formatPerfPercent,
  isPerfRunActive,
  perfOutcomeColor,
  perfStatusColor,
} from '../utils/perf'
import {
  aggregatePerfSuiteMetrics,
  perfMetricCardClass,
  perfNoticeBoxClass,
} from '../utils/perfRunView'
import { PerfSuiteRunReportItem, type PerfSuiteItemTab } from './PerfSuiteRunReportItem'

const { Text } = Typography

type ReportView = 'items' | 'snapshot'

const REPORT_VIEW_OPTIONS: Array<{ label: string; value: ReportView }> = [
  { label: '用例明细', value: 'items' },
  { label: '运行信息与快照', value: 'snapshot' },
]

type Props = {
  open: boolean
  canStop?: boolean
  stopping?: boolean
  refreshing?: boolean
  query: UseQueryResult<PerfSuiteRun, Error>
  run: PerfSuiteRun | null
  onClose: () => void
  onBackToHistory: () => void
  onRefresh: () => void
  onStop: () => void
}

function PerfSuiteSnapshotPanel({ run }: { run: PerfSuiteRun }) {
  const k6Version = run.items.find((item) => item.k6Version)?.k6Version || '-'
  return (
    <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
      <div className={perfMetricCardClass}>
        <Descriptions
          size="small"
          column={1}
          items={[
            { key: 'suite', label: '测试集', children: run.suiteName },
            { key: 'sprint', label: '迭代', children: run.sprintName || run.sprintId || '未关联' },
            { key: 'run', label: '运行 ID', children: <span className={runIdMonoClass}>{run.suiteRunId}</span> },
            { key: 'environment', label: '环境', children: run.environmentName || '-' },
            { key: 'monitoring', label: '监控接入', children: run.monitoringConnectionName || '-' },
            { key: 'mode', label: '执行方式', children: '串行 · 按用例顺序' },
            { key: 'k6', label: 'k6 版本', children: k6Version },
            { key: 'trigger', label: '发起人 ID', children: run.triggerUserId || '-' },
          ]}
        />
      </div>
      <div className="flex flex-col gap-2.5">
        <div className={perfNoticeBoxClass}>
          本次运行没有配置验收标准。平台只展示 k6 执行数据，
          <strong className="text-app-surface-text">不判定是否达标</strong>
          ；请结合 Prometheus 指标和业务指标自行判断。
        </div>
        <div className={perfNoticeBoxClass}>
          用例按顺序串行执行，前一条结束后才启动下一条；提取变量只在同一条用例的 API 步骤之间共享，跨用例不共享。
        </div>
      </div>
    </div>
  )
}

function PerfSuiteReportSummary({
  run,
  summary,
  active,
  canStop,
  stopping,
  refreshing,
  view,
  onViewChange,
  onBackToHistory,
  onRefresh,
  onStop,
}: {
  run: PerfSuiteRun
  summary: ReturnType<typeof aggregatePerfSuiteMetrics>
  active: boolean
  canStop?: boolean
  stopping?: boolean
  refreshing?: boolean
  view: ReportView
  onViewChange: (view: ReportView) => void
  onBackToHistory: () => void
  onRefresh: () => void
  onStop: () => void
}) {
  return (
    <div className={runReportStaticClass}>
      <div className={runReportHeadClass}>
        <div className={runReportHeadMainClass}>
          <div className={runReportTitleClass}>
            <Text strong>运行结果</Text>
            <Tag color={perfStatusColor(run.status)}>{PERF_STATUS_LABELS[run.status]}</Tag>
            {run.outcome ? (
              <Tag color={perfOutcomeColor(run.outcome)}>{PERF_OUTCOME_LABELS[run.outcome]}</Tag>
            ) : (
              <Tag>未判定</Tag>
            )}
            {active ? (
              <span className="text-xs text-app-surface-text-muted">串行执行中，前一条结束后启动下一条</span>
            ) : null}
          </div>
          <div className={runReportMetaClass}>
            <span>环境：{run.environmentName || '-'}</span>
            <span>监控接入：{run.monitoringConnectionName || '-'}</span>
            <span>迭代：{run.sprintName || run.sprintId || '未关联'}</span>
            <span>开始：{formatTime(run.startedAt ?? run.createdAt)}</span>
            <span>结束：{run.finishedAt ? formatTime(run.finishedAt) : '-'}</span>
            <span>总耗时：{formatPerfDuration(run.durationMs)}</span>
          </div>
        </div>
        <div className={runReportHeadActionsClass}>
          <Button icon={<HistoryOutlined />} onClick={onBackToHistory}>运行记录</Button>
          <ActionButton operation="refresh" loading={refreshing} onClick={onRefresh}>
            刷新报告
          </ActionButton>
          {canStop && active ? (
            <Button
              danger
              icon={<StopOutlined />}
              loading={stopping}
              disabled={run.status === 'stopping'}
              onClick={onStop}
            >
              {run.status === 'stopping' ? '正在停止' : '停止运行'}
            </Button>
          ) : null}
        </div>
      </div>

      <div className={runReportSummaryGridClass}>
        <div className={runReportSummaryItemClass}>
          <span>用例进度</span>
          <strong>{summary.finished}/{summary.total}</strong>
        </div>
        <div className={`${runReportSummaryItemClass} ${runReportSummarySuccessClass}`}>
          <span>已完成</span>
          <strong>{run.completedCount}</strong>
        </div>
        <div className={`${runReportSummaryItemClass} ${runReportSummaryFailedClass}`}>
          <span>失败</span>
          <strong>{run.failedCount}</strong>
        </div>
        <div className={`${runReportSummaryItemClass} ${runReportSummarySkippedClass}`}>
          <span>跳过</span>
          <strong>{run.skippedCount}</strong>
        </div>
        <div className={runReportSummaryItemClass}>
          <span>总请求 / P95 / 失败率</span>
          <strong>
            {summary.requests.toLocaleString('zh-CN')} · {formatPerfMetric(summary.p95, 1, ' ms')} · {formatPerfPercent(summary.failureRate)}
          </strong>
        </div>
        <div className={runReportSummaryItemClass}>
          <span>报告 ID</span>
          <strong>{run.suiteRunId}</strong>
        </div>
      </div>

      {run.errorMessage ? (
        <Alert showIcon type="error" title={run.errorMessage} className={runResultAlertClass} />
      ) : null}
      {summary.hasRemoteWriteError ? (
        <Alert showIcon type="warning" title="部分用例的监控数据写入失败" className={runResultAlertClass} />
      ) : null}

      <Segmented
        className="api-case-run-result-segmented"
        options={REPORT_VIEW_OPTIONS}
        value={view}
        onChange={(value) => onViewChange(value as ReportView)}
      />
    </div>
  )
}

export function PerfSuiteRunReportModal({
  open,
  canStop,
  stopping,
  refreshing,
  query,
  run,
  onClose,
  onBackToHistory,
  onRefresh,
  onStop,
}: Props) {
  const [view, setView] = useState<ReportView>('items')
  const [expandedIds, setExpandedIds] = useState<string[]>([])
  const [itemTabs, setItemTabs] = useState<Record<string, PerfSuiteItemTab>>({})
  const viewRef = useViewMotion(REPORT_VIEW_OPTIONS.findIndex((option) => option.value === view))

  const runId = run?.suiteRunId ?? ''
  useEffect(() => {
    setView('items')
    setExpandedIds([])
    setItemTabs({})
  }, [runId])

  const items = useMemo(() => run?.items ?? [], [run])
  const summary = useMemo(() => aggregatePerfSuiteMetrics(items), [items])
  const active = isPerfRunActive(run?.status)

  function toggleItem(itemId: string) {
    setExpandedIds((current) =>
      current.includes(itemId) ? current.filter((id) => id !== itemId) : [...current, itemId],
    )
  }

  return (
    <Modal
      mask={{ closable: false }}
      open={open}
      title={run?.suiteName ? `性能测试集报告 · ${run.suiteName}` : '性能测试集报告'}
      width={1180}
      footer={null}
      onCancel={onClose}
      destroyOnHidden
      rootClassName={cx('api-collection-run-report-modal-root', styles.root, styles.reportRoot)}
      className="api-collection-run-report-modal"
    >
      {query.error && !run ? (
        <Alert showIcon type="error" title={getErrorMessage(query.error)} />
      ) : query.isLoading && !run ? (
        <Empty description="性能测试集报告加载中..." image={Empty.PRESENTED_IMAGE_SIMPLE} />
      ) : run ? (
        <div className={runReportLayoutClass}>
          <PerfSuiteReportSummary
            run={run}
            summary={summary}
            active={active}
            canStop={canStop}
            stopping={stopping}
            refreshing={refreshing}
            view={view}
            onViewChange={setView}
            onBackToHistory={onBackToHistory}
            onRefresh={onRefresh}
            onStop={onStop}
          />

          <div ref={viewRef} className={runReportScrollClass}>
            <div className={`${runReportContentClass} ${runReportContentInnerClass}`}>
              {view === 'snapshot' ? (
                <PerfSuiteSnapshotPanel run={run} />
              ) : items.length === 0 ? (
                <Empty description="本次运行没有用例明细" image={Empty.PRESENTED_IMAGE_SIMPLE} />
              ) : (
                <div className={runReportListClass}>
                  {items.map((item) => (
                    <PerfSuiteRunReportItem
                      key={item.itemId}
                      item={item}
                      expanded={expandedIds.includes(item.itemId)}
                      activeTab={itemTabs[item.itemId] ?? 'metrics'}
                      onToggle={() => toggleItem(item.itemId)}
                      onTabChange={(tab) => setItemTabs((current) => ({ ...current, [item.itemId]: tab }))}
                    />
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>
      ) : (
        <Empty description="暂无性能测试集报告" image={Empty.PRESENTED_IMAGE_SIMPLE} />
      )}
    </Modal>
  )
}
