import type { InfiniteData, UseInfiniteQueryResult } from '@tanstack/react-query'
import { Alert, Button, Empty, Modal, Select, Tag } from 'antd'
import type { ListResponse } from '@/shared/api/request'
import {
  runHistoryItemClass,
  runHistoryItemErrorClass,
  runHistoryItemIdClass,
  runHistoryItemLinkClass,
  runHistoryItemMainClass,
  runHistoryItemMetaClass,
  runHistoryItemSideClass,
  runHistoryItemTitleClass,
  runHistoryLayoutClass,
  runHistoryListClass,
  runHistoryMoreClass,
  statCardLabelClass,
} from '@/shared/utils/surfaceClasses'
import { formatTime, getErrorMessage } from '@/utils/format'
import type { PerfRunStatus, PerfSuiteRunSummary } from '../types'
import {
  PERF_OUTCOME_LABELS,
  PERF_STATUS_LABELS,
  formatPerfDuration,
  perfOutcomeColor,
  perfStatusColor,
} from '../utils/perf'
import { PERF_STATUS_FILTER_OPTIONS, perfHistoryFilterRowClass } from '../utils/perfRunView'

type Props = {
  open: boolean
  suiteName?: string
  statusFilter: 'all' | PerfRunStatus
  onStatusFilterChange: (value: 'all' | PerfRunStatus) => void
  onClose: () => void
  query: UseInfiniteQueryResult<InfiniteData<ListResponse<PerfSuiteRunSummary>>, Error>
  runs: PerfSuiteRunSummary[]
  total: number
  onSelectRun: (run: PerfSuiteRunSummary) => void
}

export function PerfSuiteRunHistoryModal({
  open,
  suiteName,
  statusFilter,
  onStatusFilterChange,
  onClose,
  query,
  runs,
  total,
  onSelectRun,
}: Props) {
  const remainingCount = Math.max(0, total - runs.length)

  return (
    <Modal
      mask={{ closable: false }}
      open={open}
      title={suiteName ? `运行记录 · ${suiteName}` : '运行记录'}
      width={820}
      footer={null}
      onCancel={onClose}
      destroyOnHidden
      className="api-collection-run-history-modal"
    >
      <div className={runHistoryLayoutClass}>
        <div className={perfHistoryFilterRowClass}>
          <span className={statCardLabelClass}>
            共 {total} 条测试集运行 · 结果统一未判定
          </span>
          <Select
            size="small"
            className="min-w-[130px]"
            aria-label="筛选测试集运行状态"
            value={statusFilter}
            options={PERF_STATUS_FILTER_OPTIONS}
            onChange={(value) => onStatusFilterChange(value as 'all' | PerfRunStatus)}
          />
        </div>

        {query.error ? (
          <Alert showIcon type="error" title={getErrorMessage(query.error)} />
        ) : query.isLoading ? (
          <Empty description="运行记录加载中..." image={Empty.PRESENTED_IMAGE_SIMPLE} />
        ) : runs.length === 0 ? (
          <Empty description="暂无运行记录" image={Empty.PRESENTED_IMAGE_SIMPLE} />
        ) : (
          <div className={runHistoryListClass}>
            {runs.map((item) => (
              <button
                key={item.suiteRunId}
                type="button"
                className={runHistoryItemClass}
                onClick={() => onSelectRun(item)}
              >
                <div className={runHistoryItemMainClass}>
                  <div className={runHistoryItemTitleClass}>
                    <strong>{formatTime(item.startedAt ?? item.createdAt)}</strong>
                    <Tag color={perfStatusColor(item.status)}>{PERF_STATUS_LABELS[item.status]}</Tag>
                    {item.outcome ? (
                      <Tag color={perfOutcomeColor(item.outcome)}>
                        {PERF_OUTCOME_LABELS[item.outcome]}
                      </Tag>
                    ) : (
                      <Tag>未判定</Tag>
                    )}
                    {item.environmentName ? <Tag>{item.environmentName}</Tag> : null}
                    {item.monitoringConnectionName ? (
                      <Tag>{item.monitoringConnectionName}</Tag>
                    ) : null}
                  </div>
                  <div className={runHistoryItemMetaClass}>
                    <span>总数：{item.totalCount}</span>
                    <span>完成：{item.completedCount}</span>
                    <span>失败：{item.failedCount}</span>
                    <span>跳过：{item.skippedCount}</span>
                    <span>耗时：{formatPerfDuration(item.durationMs)}</span>
                    <span>结束：{item.finishedAt ? formatTime(item.finishedAt) : '-'}</span>
                  </div>
                  {item.errorMessage ? (
                    <div className={runHistoryItemErrorClass}>{item.errorMessage}</div>
                  ) : null}
                </div>
                <div className={runHistoryItemSideClass}>
                  <span className={runHistoryItemIdClass}>{item.suiteRunId}</span>
                  <span className={runHistoryItemLinkClass}>查看报告</span>
                </div>
              </button>
            ))}
            {remainingCount > 0 ? (
              <div className={runHistoryMoreClass}>
                <Button
                  size="small"
                  loading={query.isFetchingNextPage}
                  onClick={() => void query.fetchNextPage()}
                >
                  显示更多（还剩 {remainingCount} 条）
                </Button>
              </div>
            ) : null}
          </div>
        )}
      </div>
    </Modal>
  )
}
