import { CalendarOutlined, FileTextOutlined } from '@ant-design/icons'
import { Button, Tooltip } from 'antd'
import { ProjectActionButton } from '@/domain/projects/components/ProjectActionButton'
import type { Sprint } from '@/domain/projects/types'
import { useSprintDetailPage } from '../hooks/useSprintDetailPage'
import { snapshotDate } from '../utils/sprintMetrics'
import { sprintOverviewStackClass, sprintTwoColGridClass } from '../utils/sprintSurfaceClasses'
import { BugRiskOverviewCard, TestExecutionOverviewCard } from './SprintDashboardCards'
import { SprintDrilldownSection } from './SprintDrilldownCards'
import { SprintKpiStrip } from './SprintKpiStrip'
import { TestReportGenerateDrawer } from './SprintReportGenerateDrawer'
import { TestReportMarkdownModal } from './SprintReportMarkdownModal'
import { SprintTrendPanel } from './SprintTrendPanel'
import { SprintWorkspaceToolbar, type SprintWorkspaceView } from './SprintWorkspaceToolbar'
import { TestReportHistoryDrawer } from './TestReportHistoryDrawer'

export function SprintEmbeddedDashboard({
  projectId,
  sprintId,
  sprint,
  requirementTotal,
  onChangeView,
}: {
  projectId: string
  sprintId: string
  sprint: Sprint
  requirementTotal: number
  onChangeView: (view: SprintWorkspaceView) => void
}) {
  const page = useSprintDetailPage({ projectId, sprintId, sprint, enabled: true })
  const snapshotCopy = page.currentMetricsQuery.data
    ? `统计快照 ${snapshotDate(page.currentMetricsQuery.data)}`
    : '今日暂无快照'

  return (
    <section className="tp-board tp-list-panel sprint-overview-frame flex min-h-0 min-w-0 flex-col overflow-hidden">
      <SprintWorkspaceToolbar
        sprint={sprint}
        activeView="metrics"
        requirementTotal={requirementTotal}
        onChangeView={onChangeView}
        extraMeta={
          <span className="inline-flex items-center gap-1 whitespace-nowrap text-[12px] leading-[18px] tabular-nums text-[var(--srf-text-muted)]">
            <CalendarOutlined aria-hidden="true" />
            <span>{snapshotCopy}</span>
          </span>
        }
        actions={
          <>
            <ProjectActionButton
              action="execute"
              className="action-btn-read"
              operation="refresh"
              loading={page.generateMetricsMutation.isPending}
              onClick={() => page.generateMetricsMutation.mutate()}
            >
              更新数据
            </ProjectActionButton>
            <Button onClick={() => page.setReportHistoryOpen(true)}>报告历史</Button>
            <Tooltip title={page.canViewLatestReport ? '查看最近一次成功报告' : '暂无可查看的成功报告'}>
              <Button
                icon={<FileTextOutlined />}
                disabled={!page.canViewLatestReport}
                onClick={() => {
                  if (page.latestSuccessfulReport) page.handleViewReport(page.latestSuccessfulReport)
                }}
              >
                查看报告
              </Button>
            </Tooltip>
            <ProjectActionButton
              action="execute"
              type="primary"
              icon={<FileTextOutlined />}
              loading={page.isReportGenerating}
              disabled={page.isReportGenerating}
              onClick={page.handleOpenReportDrawer}
            >
              {page.isReportGenerating ? '生成报告中' : '生成测试报告'}
            </ProjectActionButton>
          </>
        }
      />

      <div className="sprint-overview-panel-body flex min-h-0 flex-1 flex-col overflow-auto bg-[var(--app-shell-bg)] p-4">
        <div className={sprintOverviewStackClass}>
          <SprintKpiStrip metrics={page.latestMetrics} history={page.historyMetrics} />

          <div className={sprintTwoColGridClass}>
            <TestExecutionOverviewCard metrics={page.latestMetrics} />
            <BugRiskOverviewCard bug={page.latestMetrics.bug} />
          </div>

          <SprintTrendPanel page={page} />

          <SprintDrilldownSection
            sprintId={page.sprintId}
            testOrders={page.testOrders}
            testOrdersTotal={page.testOrdersTotal}
            testOrdersLoading={page.testOrdersLoading}
            requirements={page.requirements}
            requirementsTotal={page.requirementsTotal}
            requirementsLoading={page.requirementsLoading}
            onOpenRequirements={() => onChangeView('requirements')}
          />
        </div>
      </div>

      <TestReportGenerateDrawer
        open={page.reportDrawerOpen}
        projectId={page.projectId}
        form={page.reportForm}
        snapshotDate={page.todayDate}
        loading={page.createReportRunMutation.isPending}
        error={page.createReportRunMutation.error}
        onClose={page.closeReportDrawer}
        onFinish={page.handleCreateReportRun}
      />
      <TestReportHistoryDrawer
        key={`${page.projectId}:${page.sprintId}`}
        open={page.reportHistoryOpen}
        projectId={page.projectId}
        sprintId={page.sprintId}
        onClose={() => page.setReportHistoryOpen(false)}
        onView={(run) => {
          page.setReportHistoryOpen(false)
          page.handleViewReport(run)
        }}
      />
      <TestReportMarkdownModal
        open={Boolean(page.reportModalRunId)}
        run={page.reportRunDetailQuery.data}
        loading={page.reportRunDetailQuery.isLoading}
        error={page.reportRunDetailQuery.error ?? page.downloadReportPdfMutation.error}
        downloading={page.downloadReportPdfMutation.isPending}
        onClose={page.closeReportModal}
        onDownloadPdf={page.handleDownloadReportPdf}
      />
    </section>
  )
}
