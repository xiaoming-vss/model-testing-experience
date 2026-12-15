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
import type { PerfRunStatus, PerfRunSummary } from '../types'
import {
  reportPath,
  workerOutcomeLabel,
  PERF_STATUS_LABELS,
  formatPerfDuration,
  perfOutcomeColor,
  perfStatusColor,
} from '../utils/perf'
import {
  PERF_STATUS_FILTER_OPTIONS,
  perfHistoryFilterRowClass,
  perfHistorySideActionsClass,
} from '../utils/perfRunView'

type Props = {
  open: boolean
  caseName?: string
  selectedRunId?: string
  statusFilter: 'all' | PerfRunStatus
  onStatusFilterChange: (value: 'all' | PerfRunStatus) => void
  onClose: () => void
  query: UseInfiniteQueryResult<InfiniteData<ListResponse<PerfRunSummary>>, Error>
  runs: PerfRunSummary[]
  total: number
  onSelectForConsole: (run: PerfRunSummary) => void
}

export function PerfCaseRunHistoryModal({
  open,
  caseName,
  selectedRunId,
  statusFilter,
  onStatusFilterChange,
  onClose,
  query,
  runs,
  total,
  onSelectForConsole,
}: Props) {
  const remainingCount = Math.max(0, total - runs.length)

  return (
    <Modal
      mask={{ closable: false }}
      open={open}
      title={caseName ? `单用例运行记录 · ${caseName}` : '单用例运行记录'}
      width={780}
      footer={null}
      onCancel={onClose}
      destroyOnHidden
      className="api-collection-run-history-modal"
    >
      <div className={runHistoryLayoutClass}>
        <div className={perfHistoryFilterRowClass}>
          <span className={statCardLabelClass}>
            共 {total} 条手动单用例运行 · 点击回填至底部控制台
          </span>
          <Select
            size="small"
            className="min-w-[130px]"
            aria-label="筛选单用例运行状态"
            value={statusFilter}
            options={PERF_STATUS_FILTER_OPTIONS}
            onChange={(value) => onStatusFilterChange(value as 'all' | PerfRunStatus)}
          />
        </div>

        {query.error ? (
          <Alert showIcon type="error" title={getErrorMessage(query.error)} />
        ) : query.isLoading ? (
          <Empty description="单用例运行记录加载中..." image={Empty.PRESENTED_IMAGE_SIMPLE} />
        ) : runs.length === 0 ? (
          <Empty description="当前用例暂无手动运行记录" image={Empty.PRESENTED_IMAGE_SIMPLE} />
        ) : (
          <div className={runHistoryListClass}>
            {runs.map((item) => {
              const current = item.runId === selectedRunId
              return (
                <div
                  key={item.runId}
                  role="button"
                  tabIndex={0}
                  className={`${runHistoryItemClass}${current ? ' border-[var(--app-accent)]' : ''}`}
                  onClick={() => onSelectForConsole(item)}
                  onKeyDown={(event) => {
                    if (event.key === 'Enter' || event.key === ' ') {
                      event.preventDefault()
                      onSelectForConsole(item)
                    }
                  }}
                >
                  <div className={runHistoryItemMainClass}>
                    <div className={runHistoryItemTitleClass}>
                      <strong>{formatTime(item.startedAt ?? item.createdAt)}</strong>
                      <Tag color={perfStatusColor(item.status)}>{PERF_STATUS_LABELS[item.status]}</Tag>
                      {item.outcome ? (
                        <Tag color={perfOutcomeColor(item.outcome)}>
                          {workerOutcomeLabel(item.outcome)}
                        </Tag>
                      ) : (
                        <Tag>未判定</Tag>
                      )}
                      <Tag>v{item.caseVersion}</Tag>
                      {item.environmentName ? <Tag>{item.environmentName}</Tag> : null}
                      {item.monitoringConnectionName ? (
                        <Tag>{item.monitoringConnectionName}</Tag>
                      ) : null}
                      {item.flags?.includes('remote_write_error') ? (
                        <Tag color="warning">监控写入失败</Tag>
                      ) : null}
                    </div>
                    <div className={runHistoryItemMetaClass}>
                      <span>耗时：{formatPerfDuration(item.durationMs)}</span>
                      <span>结束：{item.finishedAt ? formatTime(item.finishedAt) : '-'}</span>
                      {item.k6Version ? <span>k6：{item.k6Version}</span> : null}
                    </div>
                    {item.errorMessage ? (
                      <div className={runHistoryItemErrorClass}>{item.errorMessage}</div>
                    ) : null}
                  </div>
                  <div className={runHistoryItemSideClass}>
                    <span className={runHistoryItemIdClass}>{item.runId}</span>
                    <div className={perfHistorySideActionsClass}>
                      <span className={runHistoryItemLinkClass}>在控制台查看</span>
                      <Button
                        size="small"
                        type="link"
                        href={reportPath(item.runId)}
                        target="_blank"
                        rel="noopener"
                        onKeyDown={event => event.stopPropagation()}
                        className="h-auto p-0 text-xs"
                        onClick={(event) => {
                          event.stopPropagation()
                        }}
                      >
                        查看报告 ↗
                      </Button>
                    </div>
                  </div>
                </div>
              )
            })}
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
