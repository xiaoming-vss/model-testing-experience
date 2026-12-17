import { useMemo, useState } from 'react'
import { Alert, Button, Table, Typography } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { ActionButton } from '@/shared/components/ActionButton'
import { ListEmptyState } from '@/shared/components/ListEmptyState'
import { ListSurface } from '@/shared/components/ListSurface'
import { cx } from '@/shared/utils/cx'
import type { AuditEvent } from '../api/agent.api'
import { formatAgentTime, operationLabel } from './agentHubMeta'
import {
  agentMediumTextClass,
  agentRowGap1Class,
  agentRowGap2Class,
  agentRowWrapGap2Class,
  agentSecondaryTextClass,
  agentTabularMetaClass,
  agentToolbarLeftClass,
  agentToolbarRightClass,
} from './agentHubClasses'

type OutcomeFilter = 'all' | 'ok' | 'denied'

type Props = {
  items: AuditEvent[]
  isFetching: boolean
  isError: boolean
  hasMore: boolean
  page: number
  onPageChange: (nextPage: number) => void
  onRefresh: () => void
}

const columns: ColumnsType<AuditEvent> = [
  {
    title: '时间',
    dataIndex: 'createdAt',
    width: 180,
    render: (value: string) => <span className="tabular-nums text-[var(--srf-text-secondary)]">{formatAgentTime(value)}</span>,
  },
  {
    title: '操作',
    dataIndex: 'operation',
    render: (op: string) => (
      <div className={agentRowWrapGap2Class}>
        <span className={agentMediumTextClass}>{operationLabel(op)}</span>
        <span className="font-mono text-[11.5px] text-[var(--srf-text-muted)]">{op}</span>
      </div>
    ),
  },
  {
    title: '结果',
    dataIndex: 'outcome',
    width: 120,
    render: (outcome: number) => (
      <span className={cx('tp-tone-tag', outcome === 0 ? 'tone-green' : 'tone-red')}>
        {outcome === 0 ? '成功' : `拒绝 ${outcome}`}
      </span>
    ),
  },
  {
    title: '来源授权',
    dataIndex: 'grantId',
    ellipsis: true,
    render: (grantId?: string) => (
      <span className="font-mono text-[12px] text-[var(--srf-text-secondary)]">
        {grantId ?? '设备授权'}
      </span>
    ),
  },
  {
    title: '事件 ID',
    dataIndex: 'eventId',
    width: 220,
    render: (eventId: string) => (
      <Typography.Text ellipsis copyable className="font-mono text-[12px]">
        {eventId}
      </Typography.Text>
    ),
  },
]

export function AuditLogsSection({
  items,
  isFetching,
  isError,
  hasMore,
  page,
  onPageChange,
  onRefresh,
}: Props) {
  const [outcomeFilter, setOutcomeFilter] = useState<OutcomeFilter>('all')

  const filtered = useMemo(() => items.filter(item => {
    if (outcomeFilter === 'ok') return item.outcome === 0
    if (outcomeFilter === 'denied') return item.outcome !== 0
    return true
  }), [items, outcomeFilter])

  const chips: { value: OutcomeFilter; label: string }[] = [
    { value: 'all', label: '全部' },
    { value: 'ok', label: '成功' },
    { value: 'denied', label: '拒绝' },
  ]

  return (
    <ListSurface
      ariaLabelledBy="agent-audit-title"
      scrollAriaBusy={isFetching}
      notices={isError ? (
        <div className="px-4 pt-3">
          <Alert type="error" showIcon title="加载失败，请刷新" />
        </div>
      ) : null}
      toolbar={(
        <div className="tp-list-toolbar">
          <div className={agentToolbarLeftClass}>
            <h2 id="agent-audit-title" className="tp-list-title">审计记录</h2>
            <span className={agentSecondaryTextClass}>最近 90 天</span>
            <div role="group" aria-label="按结果筛选" className={agentRowGap1Class}>
              {chips.map(chip => (
                <button
                  key={chip.value}
                  type="button"
                  className={cx('tp-chip', outcomeFilter === chip.value && 'active')}
                  aria-pressed={outcomeFilter === chip.value}
                  onClick={() => setOutcomeFilter(chip.value)}
                >
                  {chip.label}
                </button>
              ))}
            </div>
          </div>
          <div className={agentToolbarRightClass}>
            <ActionButton operation="refresh" loading={isFetching} onClick={onRefresh} />
          </div>
        </div>
      )}
      footer={(
        <>
          <span className={agentTabularMetaClass}>
            当前页显示 {filtered.length} 条记录
          </span>
          <div className={agentRowGap2Class}>
            <Button size="small" disabled={page === 1} onClick={() => onPageChange(page - 1)}>上一页</Button>
            <span className={agentTabularMetaClass}>第 {page} 页</span>
            <Button size="small" disabled={!hasMore} onClick={() => onPageChange(page + 1)}>下一页</Button>
          </div>
        </>
      )}
    >
      {filtered.length === 0 ? (
        <ListEmptyState description="暂无记录" />
      ) : (
        <Table<AuditEvent>
          className="tp-list-table"
          rowKey="eventId"
          columns={columns}
          dataSource={filtered}
          pagination={false}
          scroll={{ x: 760 }}
        />
      )}
    </ListSurface>
  )
}
