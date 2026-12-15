import { Descriptions, Flex, Table, Typography } from 'antd'
import type { DatabaseHealth } from '../api/runtime.api'

export function DatabasePanel({ data }: { data: DatabaseHealth }) {
  const { locks, tables } = data
  return <Flex vertical gap="middle">
    <Descriptions title="当前服务进程" size="small" column={{ xs: 1, sm: 2, lg: 3 }} items={[
      { key: 'total', label: '累计执行', children: data.total },
      { key: 'slow', label: '慢查询（≥ 500 ms）', children: data.slow },
      { key: 'errors', label: '执行错误', children: data.errors },
      { key: 'latency', label: 'P95 / P99', children: data.samples ? data.p95 + ' / ' + data.p99 + ' ms' : '暂无样本' },
      { key: 'samples', label: '近期样本数', children: data.samples },
      { key: 'pool', label: '在用 / 常驻池大小 / 溢出', children: [data.checkedout, data.size, data.overflow].map(v => v ?? '—').join(' / ') },
    ]} />
    <Descriptions title="MySQL 实例" size="small" column={{ xs: 1, sm: 2, lg: 4 }} items={[
      { key: 'current', label: '当前行锁等待', children: locks.innodb_row_lock_current_waits ?? '—' },
      { key: 'waits', label: '累计行锁等待', children: locks.innodb_row_lock_waits ?? '—' },
      { key: 'time', label: '累计等待（ms）', children: locks.innodb_row_lock_time ?? '—' },
      { key: 'deadlocks', label: '累计死锁', children: locks.innodb_deadlocks ?? '—' },
    ]} />
    <Typography.Text type="secondary">当前库容量最大的 10 张表，含索引。行数为估算值。</Typography.Text>
    <Table className="tp-list-table" pagination={false} dataSource={tables} rowKey="name" columns={[
      { title: '表名', dataIndex: 'name' },
      { title: '估算行数', dataIndex: 'rows' },
      { title: '容量（MiB）', render: (_, row) => (row.bytes / 1048576).toFixed(2) },
    ]} />
  </Flex>
}
