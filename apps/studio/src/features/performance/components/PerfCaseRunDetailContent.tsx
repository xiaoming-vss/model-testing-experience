import { CopyOutlined } from '@ant-design/icons'
import { Alert, Button, Descriptions, Table, Typography } from 'antd'
import type { TableProps } from 'antd'
import { message } from '@/shared/utils/feedback'
import {
  runIdMonoClass,
  statCardLabelClass,
  statCardNoteClass,
} from '@/shared/utils/surfaceClasses'
import { formatTime } from '@/utils/format'
import type { PerfDataFile, PerfRun } from '../types'
import {
  formatPerfDuration,
  formatPerfFileSize,
  formatPerfMetric,
  formatPerfPercent,
  type PerfMetricSummary,
  performanceChains,
} from '../utils/perf'
import {
  copyPerfLogText,
  perfCardHeadingClass,
  perfMetricCardClass,
  perfMetricValueClass,
  perfNoticeBoxClass,
  perfSectionStackClass,
  perfSectionStackSmClass,
  perfTerminalLogClass,
} from '../utils/perfRunView'

const { Text } = Typography

export type PerfCaseRunTab = 'overview' | 'logs' | 'snapshot'

const FILE_COLUMNS: TableProps<PerfDataFile>['columns'] = [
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

type Overview = {
  metrics: PerfMetricSummary
  durationMs: number
  liveMessage: string
  unavailable: boolean
}

function PerfCaseRunMetricCards({ metrics, durationMs }: Overview) {
  const cards = [
    { label: '总请求数', value: metrics.requests?.toLocaleString('zh-CN') ?? '—', note: 'http_reqs' },
    { label: '总迭代数', value: metrics.iterations?.toLocaleString('zh-CN') ?? '—', note: 'iterations' },
    { label: '总耗时', value: formatPerfDuration(durationMs), note: '运行时间' },
    { label: '平均速率', value: formatPerfMetric(metrics.rps, 1, ' req/s'), note: 'http_reqs.rate' },
    { label: 'P95 延迟', value: formatPerfMetric(metrics.p95, 1, ' ms'), note: 'http_req_duration' },
    { label: 'P99 延迟', value: formatPerfMetric(metrics.p99, 1, ' ms'), note: 'http_req_duration' },
    { label: '失败率', value: formatPerfPercent(metrics.failureRate), note: 'http_req_failed' },
  ]

  return (
    <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4 xl:grid-cols-7">
      {cards.map((card) => (
        <div key={card.label} className={perfMetricCardClass}>
          <div className={statCardLabelClass}>{card.label}</div>
          <div className={perfMetricValueClass}>{card.value}</div>
          <div className={statCardNoteClass}>{card.note}</div>
        </div>
      ))}
    </div>
  )
}

export function PerfCaseRunDetailContent({ run, tab, overview }: {
  run: PerfRun; tab: PerfCaseRunTab; overview?: Overview
}) {

  async function handleCopy() {
    const ok = await copyPerfLogText(run.logTail || '')
    if (ok) message.success('k6 日志已复制')
  }

  if (tab === 'logs') {
    return (
      <div className={perfSectionStackSmClass}>
        <div className="flex items-center justify-between gap-2 text-xs text-app-surface-text-muted">
          <span>脱敏后的 k6 日志尾部（{run.k6Version || '-'}）</span>
          <Button size="small" icon={<CopyOutlined />} disabled={!run.logTail} onClick={() => void handleCopy()}>
            复制日志
          </Button>
        </div>
        <pre className={perfTerminalLogClass}>{run.logTail || '暂无日志'}</pre>
      </div>
    )
  }

  if (tab === 'snapshot') {
    return (
      <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
        <div className={perfMetricCardClass}>
          <div className={perfCardHeadingClass}>运行信息与监控快照</div>
          <Descriptions
            size="small"
            column={1}
            items={[
              { key: 'case', label: '用例', children: `${run.caseName} · v${run.caseVersion}` },
              { key: 'run', label: '运行 ID', children: <span className={runIdMonoClass}>{run.runId}</span> },
              { key: 'environment', label: '环境', children: run.environmentName || '-' },
              { key: 'monitoring', label: '监控接入', children: run.monitoring?.name || run.monitoringConnectionName || '-' },
              { key: 'url', label: 'Remote Write', children: <span className={runIdMonoClass}>{run.monitoring?.remoteWriteUrl || '-'}</span> },
              { key: 'k6', label: 'k6 / 模板', children: `${run.k6Version || '-'} · ${run.templateVersion || '-'}` },
              { key: 'script', label: '脚本 SHA-256', children: <span className={runIdMonoClass}>{run.scriptSha256 || '-'}</span> },
              { key: 'trigger', label: '发起人 ID', children: run.triggerUserId || '-' },
              { key: 'created', label: '创建时间', children: formatTime(run.createdAt) },
            ]}
          />
        </div>
        <div className={perfSectionStackClass}>
          <div className={perfMetricCardClass}>
            <div className={perfCardHeadingClass}>冻结数据文件</div>
            <Table<PerfDataFile>
              size="small"
              rowKey="fileId"
              columns={FILE_COLUMNS}
              dataSource={run.dataFiles}
              pagination={false}
              locale={{ emptyText: '未使用数据文件' }}
            />
          </div>
          {run.runner ? (
            <div className={perfMetricCardClass}>
              <div className="mb-1.5 text-xs font-semibold text-app-surface-text">执行器信息</div>
              <pre className="max-h-[160px] overflow-auto rounded-md bg-app-surface-hover p-2.5 font-mono text-[11px] leading-5 whitespace-pre-wrap">
                {JSON.stringify(run.runner, null, 2)}
              </pre>
            </div>
          ) : !run.monitoring ? (
            <Text type="secondary" className="text-xs">本次运行未记录额外执行器信息。</Text>
          ) : null}
        </div>
      </div>
    )
  }

  return (
    <div className={perfSectionStackClass}>
      {run.errorMessage ? <Alert showIcon type="error" title={run.errorMessage} /> : null}
      {run.flags?.includes('remote_write_error') ? (
        <Alert showIcon type="warning" title="监控数据写入失败" />
      ) : null}
      {overview?.liveMessage ? (
        <Alert showIcon type={overview.unavailable ? 'warning' : 'info'} title={overview.liveMessage} />
      ) : null}
      {overview && <PerfCaseRunMetricCards {...overview} />}
      <ChainResults run={run} />
      <div className={perfNoticeBoxClass}>
        本页展示 k6 执行数据，阈值结果以本次运行冻结的验收标准为准。
      </div>
    </div>
  )
}

export function ChainResults({run}: {run: PerfRun}) {
  const rows = performanceChains(run.summary)
  if (!rows.length) return null
  return <Table size="small" rowKey="id" pagination={false} dataSource={rows} scroll={{x:600}} columns={[
    {title:'业务链',dataIndex:'id'},
    {title:'计划启动',dataIndex:'planned',render:v=>v ?? '—'},
    {title:'实际启动',dataIndex:'started',render:v=>v ?? '—'},
    {title:'实际占比',dataIndex:'share',render:formatPerfPercent},
    {title:'成功',dataIndex:'succeeded',render:v=>v ?? '—'},
    {title:'失败',dataIndex:'failed',render:v=>v ?? '—'},
    {title:'丢弃迭代',dataIndex:'dropped',render:v=>v ?? '—'},
    {title:'业务 P95',dataIndex:'p95',render:v=>formatPerfMetric(v,1,' ms')},
  ]}/>
}
