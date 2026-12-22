import '@/shared/styles/surface-tokens.css'
import { SharedServicesPanel } from '@/features/base-services/components/SharedServicesPanel'
import { PerfMonitoringPanel } from '@/features/performance/components/PerfMonitoringPanel'
import { useState } from 'react'
import type { ReactNode } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useActiveProject } from '@/domain/projects/hooks/useActiveProject'
import { BASE_SERVICE_TABS, resolveBaseServiceTab } from '@/features/base-services/baseServiceTabs'

export function BaseServicesPage({ skillLibrary }: { skillLibrary: ReactNode }) {
  const [toolbarActions, setToolbarActions] = useState<HTMLDivElement | null>(null)
  const [searchParams] = useSearchParams()
  const { activeProjectId } = useActiveProject()
  const activeTab = resolveBaseServiceTab(searchParams.get('tab'))

  return (
    <div className="workbench-page base-services-page tp-surface">
      <div className="flex min-h-0 flex-1 flex-col">
      {activeTab === 'skills' ? skillLibrary : <section className="tp-board tp-list-panel mx-[var(--app-page-gutter)] mt-3 mb-4">
        <div className="tp-list-toolbar">
          <h1 className="tp-list-title">{BASE_SERVICE_TABS.find(option => option.key === activeTab)?.label}</h1>
          <div ref={setToolbarActions} />
        </div>
        <div className="flex min-h-0 min-w-0 flex-1 flex-col">
          {activeTab === 'monitoring'
            ? <PerfMonitoringPanel projectId={activeProjectId} toolbarActions={toolbarActions} />
            : <SharedServicesPanel projectId={activeProjectId} provider={activeTab} toolbarActions={toolbarActions} />}
        </div>
      </section>}
      </div>
    </div>
  )
}
