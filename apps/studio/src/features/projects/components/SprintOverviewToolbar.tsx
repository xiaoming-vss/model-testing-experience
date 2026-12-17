import { ArrowLeftOutlined, CalendarOutlined, FileTextOutlined } from '@ant-design/icons'
import { Button, Tag, Tooltip } from 'antd'
import dayjs from 'dayjs'
import { ProjectActionButton } from '@/domain/projects/components/ProjectActionButton'
import { goBackOrFallback } from '@/shared/utils/backNavigation'
import { snapshotDate } from '../utils/sprintMetrics'
import { sprintToolbarLeftClass } from '../utils/sprintSurfaceClasses'
import type { SprintDetailPageModel } from '../hooks/useSprintDetailPage'

const SPRINT_STATUS_META: Record<string, { label: string; color: string }> = {
  planned: { label: '未开始', color: 'default' },
  running: { label: '进行中', color: 'processing' },
  completed: { label: '已完成', color: 'success' },
}

function formatCycle(startTime?: string, endTime?: string) {
  const start = startTime && dayjs(startTime).isValid() ? dayjs(startTime).format('YYYY-MM-DD') : ''
  const end = endTime && dayjs(endTime).isValid() ? dayjs(endTime).format('YYYY-MM-DD') : ''
  if (start && end) return `周期 ${start} ~ ${end}`
  if (start) return `开始 ${start}`
  if (end) return `截止 ${end}`
  return ''
}

export function SprintOverviewToolbar({ page }: { page: SprintDetailPageModel }) {
  const {
    navigate,
    sprintQuery,
    sprintName,
    currentMetricsQuery,
    generateMetricsMutation,
    setReportHistoryOpen,
    canViewLatestReport,
    latestSuccessfulReport,
    handleViewReport,
    isReportGenerating,
    handleOpenReportDrawer,
  } = page

  const rawStatus = sprintQuery.data?.status ?? ''
  const statusMeta = SPRINT_STATUS_META[rawStatus] ?? { label: rawStatus || '未知状态', color: 'default' }
  const cycleCopy = formatCycle(sprintQuery.data?.startTime, sprintQuery.data?.endTime)
  const dateCopy = currentMetricsQuery.data ? `统计快照 ${snapshotDate(currentMetricsQuery.data)}` : '今日暂无快照'

  return (
    <section className="tp-list-toolbar">
      <div className="flex w-full flex-wrap items-center justify-between gap-3">
        <div className={sprintToolbarLeftClass}>
          <Tooltip title="返回项目总览">
            <Button
              type="text"
              shape="circle"
              className="action-btn-read"
              icon={<ArrowLeftOutlined />}
              aria-label="返回项目总览"
              onClick={() => goBackOrFallback(navigate, '/projects')}
            />
          </Tooltip>
          <h1 className="tp-list-title m-0 text-[15px] font-semibold leading-6">{sprintName}</h1>
          <Tag color={statusMeta.color} className="m-0">{statusMeta.label}</Tag>
          {cycleCopy ? (
            <>
              <span className="hidden h-3.5 w-px bg-[var(--srf-divider)] md:inline-block" aria-hidden="true" />
              <span className="hidden whitespace-nowrap text-[12px] leading-[18px] tabular-nums text-[var(--srf-text-muted)] md:inline">
                {cycleCopy}
              </span>
            </>
          ) : null}
          <span className="hidden h-3.5 w-px bg-[var(--srf-divider)] sm:inline-block" aria-hidden="true" />
          <span className="inline-flex items-center gap-1.5 whitespace-nowrap text-[12px] leading-[18px] tabular-nums text-[var(--srf-text-muted)]">
            <CalendarOutlined />
            <span>{dateCopy}</span>
          </span>
        </div>

        <div className="ml-auto flex flex-wrap items-center justify-end gap-2 max-narrow:ml-0">
          <ProjectActionButton
            action="execute"
            className="action-btn-read"
            operation="refresh"
            loading={generateMetricsMutation.isPending}
            onClick={() => generateMetricsMutation.mutate()}
          >
            更新数据
          </ProjectActionButton>
          <Button onClick={() => setReportHistoryOpen(true)}>报告历史</Button>
          <Tooltip title={canViewLatestReport ? '查看最近一次成功报告' : '暂无可查看的成功报告'}>
            <Button
              icon={<FileTextOutlined />}
              disabled={!canViewLatestReport}
              onClick={() => {
                if (latestSuccessfulReport) handleViewReport(latestSuccessfulReport)
              }}
            >
              查看报告
            </Button>
          </Tooltip>
          <ProjectActionButton
            action="execute"
            type="primary"
            icon={<FileTextOutlined />}
            loading={isReportGenerating}
            disabled={isReportGenerating}
            onClick={handleOpenReportDrawer}
          >
            {isReportGenerating ? '生成报告中' : '生成测试报告'}
          </ProjectActionButton>
        </div>
      </div>
    </section>
  )
}
