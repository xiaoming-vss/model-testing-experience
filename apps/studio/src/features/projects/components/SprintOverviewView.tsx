import { BugRiskOverviewCard, TestExecutionOverviewCard } from './SprintDashboardCards'
import { SprintDrilldownSection } from './SprintDrilldownCards'
import { SprintKpiStrip } from './SprintKpiStrip'
import { SprintOverviewToolbar } from './SprintOverviewToolbar'
import { SprintTrendPanel } from './SprintTrendPanel'
import { workbenchTabsCompactClass } from '@/shared/utils/surfaceClasses'
import { sprintOverviewStackClass, sprintTwoColGridClass } from '../utils/sprintSurfaceClasses'
import type { SprintDetailPageModel } from '../hooks/useSprintDetailPage'

export function SprintOverviewView({ page }: { page: SprintDetailPageModel }) {
  return (
    <section className="tp-board tp-list-panel sprint-overview-frame min-h-0 [&>.workbench-tabs]:p-0">
      <SprintOverviewToolbar page={page} />

      <div className={`workbench-tabs ${workbenchTabsCompactClass}`}>
        <section className="workbench-panel workbench-panel-flat sprint-overview-panel sprint-overview-panel-unified flex min-h-0 flex-1 flex-col overflow-hidden">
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
              />
            </div>
          </div>
        </section>
      </div>
    </section>
  )
}
