import { useQuery } from '@tanstack/react-query'
import { CopyOutlined, DownOutlined } from '@ant-design/icons'
import { Alert, Button, Descriptions, Empty, Segmented, Table, Tag } from 'antd'
import type { TableProps } from 'antd'
import { api } from '@/services/api'
import { message } from '@/shared/utils/feedback'
import {
  runIdMonoClass,
  runReportInlineMetaClass,
  runReportItemArrowClass,
  runReportItemBodyClass,
  runReportItemClass,
  runReportItemHeadClass,
  runReportItemMetaClass,
  runReportItemOrderClass,
  runReportItemTitleClass,
  runResultAlertClass,
  statCardLabelClass,
  statCardNoteClass,
} from '@/shared/utils/surfaceClasses'
import { formatTime, getErrorMessage } from '@/utils/format'
import type { PerfDataFile, PerfSuiteRunItem } from '../types'
import {
  formatPerfDuration,
  formatPerfFileSize,
  formatPerfMetric,
  formatPerfPercent,
  perfMetricsFromSummary,
} from '../utils/perf'
import {
  PERF_ITEM_STATUS_LABELS,
  copyPerfLogText,
  formatPerfRunLoadLabel,
  isPerfItemSettled,
  perfCardHeadingClass,
  perfItemStatusColor,
  perfLogActionsRowClass,
  perfMetricCardClass,
  perfMetricGridClass,
  perfMetricValueClass,
  perfSectionStackSmClass,
  perfTerminalLogClass,
} from '../utils/perfRunView'

export type PerfSuiteItemTab = 'metrics' | 'logs' | 'snapshot'

const ITEM_TAB_OPTIONS: Array<{ label: string; value: PerfSuiteItemTab }> = [
  { label: '指标数据', value: 'metrics' },
  { label: 'k6 日志', value: 'logs' },
  { label: '数据与快照', value: 'snapshot' },
]

const DATA_FILE_COLUMNS: TableProps<PerfDataFile>['columns'] = [
  {
    title: '文件名',
    dataIndex: 'filename',
    ellipsis: true,
    render: (name: string, file: PerfDataFile) =>
      file.testDataVersion ? `${name} · v${file.testDataVersion}` : name,
  },
  {
    title: '大小',
    dataIndex: 'size',
    width: 96,
    render: (size: number) => formatPerfFileSize(size),
  },
  {
    title: 'SHA-256',
    dataIndex: 'sha256',
    ellipsis: true,
    render: (value: string) => <span className={runIdMonoClass}>{value || '-'}</span>,
  },
]

function PerfSuiteItemSnapshot({ item }: { item: PerfSuiteRunItem }) {
  const childRunQuery = useQuery({
    queryKey: ['perfRun', item.childRunId],
    queryFn: () => api.getPerfRun(item.childRunId),
    enabled: Boolean(item.childRunId),
  })
  const detail = childRunQuery.data

  if (!item.childRunId) {
    return <Empty description="该用例未生成子运行快照" image={Empty.PRESENTED_IMAGE_SIMPLE} />
  }
  if (childRunQuery.isError) {
    return <Alert showIcon type="error" title={getErrorMessage(childRunQuery.error)} />
  }
  if (childRunQuery.isPending || !detail) {
    return <Empty description="快照信息加载中..." image={Empty.PRESENTED_IMAGE_SIMPLE} />
  }

  return (
    <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
      <div className={perfMetricCardClass}>
        <Descriptions
          size="small"
          column={1}
          items={[
            { key: 'run', label: '子运行 ID', children: <span className={runIdMonoClass}>{detail.runId}</span> },
            { key: 'version', label: '用例版本', children: `v${detail.caseVersion}` },
            { key: 'load', label: '负载模型', children: formatPerfRunLoadLabel(item.load) },
            { key: 'k6', label: 'k6 / 模板', children: `${detail.k6Version || '-'} · ${detail.templateVersion || '-'}` },
            { key: 'script', label: '脚本 SHA-256', children: <span className={runIdMonoClass}>{detail.scriptSha256 || '-'}</span> },
            { key: 'monitoring', label: 'Remote Write', children: <span className={runIdMonoClass}>{detail.monitoring?.remoteWriteUrl || '-'}</span> },
          ]}
        />
      </div>
      <div className={perfMetricCardClass}>
        <div className={perfCardHeadingClass}>冻结数据文件</div>
        <Table<PerfDataFile>
          size="small"
          rowKey="fileId"
          columns={DATA_FILE_COLUMNS}
          dataSource={detail.dataFiles}
          pagination={false}
          locale={{ emptyText: '未使用数据文件' }}
        />
      </div>
    </div>
  )
}

type Props = {
  item: PerfSuiteRunItem
  expanded: boolean
  activeTab: PerfSuiteItemTab
  onToggle: () => void
  onTabChange: (tab: PerfSuiteItemTab) => void
}

export function PerfSuiteRunReportItem({ item, expanded, activeTab, onToggle, onTabChange }: Props) {
  const settled = isPerfItemSettled(item.status)
  const metrics = perfMetricsFromSummary(item.summary)
  const metricCards = [
    { label: '总请求数', value: (metrics.requests ?? 0).toLocaleString('zh-CN'), note: 'http_reqs' },
    { label: '总迭代数', value: (metrics.iterations ?? 0).toLocaleString('zh-CN'), note: 'iterations' },
    { label: '平均速率', value: formatPerfMetric(metrics.rps, 1, ' req/s'), note: 'http_reqs.rate' },
    { label: 'P95 延迟', value: formatPerfMetric(metrics.p95, 1, ' ms'), note: 'http_req_duration' },
    { label: 'P99 延迟', value: formatPerfMetric(metrics.p99, 1, ' ms'), note: 'http_req_duration' },
    { label: '失败率', value: formatPerfPercent(metrics.failureRate), note: 'http_req_failed' },
  ]

  async function handleCopyLog() {
    const ok = await copyPerfLogText(item.logTail || '')
    if (ok) message.success('k6 日志已复制')
  }

  return (
    <div className={`${runReportItemClass}${expanded ? ' expanded' : ''}`}>
      <button type="button" className={runReportItemHeadClass} onClick={onToggle}>
        <div className={runReportItemTitleClass}>
          <span className={runReportItemOrderClass}>#{item.orderNo}</span>
          <strong>{item.caseName}</strong>
          <Tag color="blue">{formatPerfRunLoadLabel(item.load)}</Tag>
          <Tag color={perfItemStatusColor(item.status)}>{PERF_ITEM_STATUS_LABELS[item.status]}</Tag>
          {item.flags?.includes('remote_write_error') ? <Tag color="warning">监控写入失败</Tag> : null}
        </div>
        <div className={runReportItemMetaClass}>
          <span>请求：{settled && item.summary ? (metrics.requests ?? 0).toLocaleString('zh-CN') : '-'}</span>
          <span>RPS：{settled && item.summary ? formatPerfMetric(metrics.rps, 1) : '-'}</span>
          <span>P95：{settled && item.summary ? formatPerfMetric(metrics.p95, 1, ' ms') : '-'}</span>
          <span>失败率：{settled && item.summary ? formatPerfPercent(metrics.failureRate) : '-'}</span>
          <span>耗时：{item.durationMs > 0 ? formatPerfDuration(item.durationMs) : '-'}</span>
          <DownOutlined className={`${runReportItemArrowClass}${expanded ? ' expanded' : ''}`} />
        </div>
      </button>

      {expanded ? (
        <div className={runReportItemBodyClass}>
          <div className={runReportInlineMetaClass}>
            <span>childRunId：{item.childRunId || '-'}</span>
            <span>开始：{item.startedAt ? formatTime(item.startedAt) : '尚未开始'}</span>
            <span>结束：{item.finishedAt ? formatTime(item.finishedAt) : '-'}</span>
            <span>k6：{item.k6Version || '-'}</span>
          </div>
          {item.errorMessage ? (
            <Alert showIcon type="error" title={item.errorMessage} className={runResultAlertClass} />
          ) : null}
          <Segmented
            className="api-case-run-result-segmented"
            options={ITEM_TAB_OPTIONS}
            value={activeTab}
            onChange={(value) => onTabChange(value as PerfSuiteItemTab)}
          />
          {activeTab === 'metrics' ? (
            settled && item.summary ? (
              <div className={perfMetricGridClass}>
                {metricCards.map((card) => (
                  <div key={card.label} className={perfMetricCardClass}>
                    <div className={statCardLabelClass}>{card.label}</div>
                    <div className={perfMetricValueClass}>{card.value}</div>
                    <div className={statCardNoteClass}>{card.note}</div>
                  </div>
                ))}
              </div>
            ) : (
              <Empty
                description={item.status === 'running' ? '用例执行中，完成后展示 k6 指标汇总...' : '该条目暂无执行指标数据'}
                image={Empty.PRESENTED_IMAGE_SIMPLE}
              />
            )
          ) : activeTab === 'logs' ? (
            <div className={perfSectionStackSmClass}>
              <div className={perfLogActionsRowClass}>
                <Button size="small" icon={<CopyOutlined />} disabled={!item.logTail} onClick={() => void handleCopyLog()}>
                  复制日志
                </Button>
              </div>
              <pre className={perfTerminalLogClass}>{item.logTail || '暂无日志'}</pre>
            </div>
          ) : (
            <PerfSuiteItemSnapshot item={item} />
          )}
        </div>
      ) : null}
    </div>
  )
}
