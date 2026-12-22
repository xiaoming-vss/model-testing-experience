import type { useStageRunPrompt } from './StageRunModal'
import { LoadingOutlined } from '@ant-design/icons'
import { Segmented, Spin } from 'antd'
import { useQueryClient } from '@tanstack/react-query'
import { lazy, Suspense, useMemo, useSyncExternalStore } from 'react'
import { createPortal } from 'react-dom'
import { canNavigateAway } from '@/shared/utils/unsavedChanges'
import type { GenerationChainStage } from '../api/generationChain.api'
import type { ConfigContinuationIdentity, ConfigExtractionTarget, InterfaceConfigCurrent } from '../api/interfaceConfig.api'
import { configCurrentKey } from '../hooks/useInterfaceConfig'
import type { RequirementRepositoryProfileWorkspace } from '../hooks/useRequirementRepositoryProfileWorkspace'
import { deriveMatchStatusBadge, deriveProfileStatusBadge } from '../utils/repositoryProfileHubStatus'
import { GenerationArtifactFrame } from './GenerationArtifactFrame'
import { RequirementRepositoryProfileReading } from './RequirementRepositoryProfileReading'

const InterfaceConfigWorkspace = lazy(() =>
  import('./InterfaceConfigWorkspace').then(module => ({ default: module.InterfaceConfigWorkspace })),
)

export type RepositoryProfileHubTab = 'profile' | 'match'

function useCachedInterfaceConfigCurrent(requirementId: string): InterfaceConfigCurrent | undefined {
  const client = useQueryClient()
  return useSyncExternalStore(
    listener => client.getQueryCache().subscribe(event => {
      if (event.type === 'updated' || event.type === 'removed') listener()
    }),
    () => client.getQueryData<InterfaceConfigCurrent>(configCurrentKey(requirementId)),
  )
}

function HubTabLabel({ label, running }: { label: string; running: boolean }) {
  if (!running) return label
  return (
    <span className="inline-flex items-center gap-1.5">
      <LoadingOutlined className="text-[11px]" aria-hidden />
      <span>{label}</span>
    </span>
  )
}

export function RepositoryProfileHubWorkspace({
  open,
  activeTab,
  onTabChange,
  onClose,
  actorId,
  projectId,
  requirementId,
  profileWorkspace,
  apiConfigStage,
  chooseConnection,
  onOpenExtraction,
  onRecordExtraction,
  headerActionContainer,
  inspectorContainer,
  inspectorActionContainer,
}: {
  open: boolean
  activeTab: RepositoryProfileHubTab
  onTabChange: (tab: RepositoryProfileHubTab) => void
  onClose: () => void
  actorId?: string
  projectId: string
  requirementId: string
  profileWorkspace: RequirementRepositoryProfileWorkspace
  apiConfigStage?: GenerationChainStage
  chooseConnection: ReturnType<typeof useStageRunPrompt>['prompt']
  onOpenExtraction: (target: ConfigExtractionTarget) => void
  onRecordExtraction?: (identity: ConfigContinuationIdentity) => void
  headerActionContainer?: HTMLElement | null
  inspectorContainer?: HTMLElement | null
  inspectorActionContainer?: HTMLElement | null
}) {
  const cachedMatchCurrent = useCachedInterfaceConfigCurrent(requirementId)
  const profileBadge = useMemo(() => deriveProfileStatusBadge(profileWorkspace), [profileWorkspace])
  const matchBadge = useMemo(
    () => deriveMatchStatusBadge(apiConfigStage, cachedMatchCurrent),
    [apiConfigStage, cachedMatchCurrent],
  )

  const handleTabSwitch = (next: RepositoryProfileHubTab) => {
    if (next === activeTab) return
    if (!canNavigateAway()) return
    onTabChange(next)
  }

  const tabOptions = useMemo(
    () => [
      { value: 'profile' as const, label: <HubTabLabel label="仓库角色" running={profileBadge.running} /> },
      { value: 'match' as const, label: <HubTabLabel label="接口匹配" running={matchBadge.running} /> },
    ],
    [profileBadge.running, matchBadge.running],
  )

  const switcher = (
    <Segmented
      className="tab-view-switch"
      size="small"
      aria-label="仓库画像视图"
      value={activeTab}
      options={tabOptions}
      onChange={value => handleTabSwitch(value as RepositoryProfileHubTab)}
    />
  )

  const title = activeTab === 'profile' ? '仓库画像 · 仓库角色' : '仓库画像 · 接口匹配'

  return (
    <>
      {open && headerActionContainer ? createPortal(switcher, headerActionContainer) : null}
      <GenerationArtifactFrame
        hideHeader
        open={open}
        title={title}
        onCancel={onClose}
        className="generation-chain-modal generation-profile-reading tp-surface"
      >
        <div className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden bg-[var(--app-shell-bg)]">
          {!headerActionContainer ? (
            <div className="flex shrink-0 items-center justify-end border-b border-[var(--app-surface-border)] bg-[var(--app-list-toolbar-bg)] px-4 py-2">
              {switcher}
            </div>
          ) : null}

          <div className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden bg-[var(--app-surface)]">
            {activeTab === 'profile' ? (
              <RequirementRepositoryProfileReading
                workspace={profileWorkspace}
                onOpenInterfaceMatch={() => handleTabSwitch('match')}
              />
            ) : (
              <Suspense
                fallback={
                  <div className="flex min-h-0 flex-1 items-center justify-center">
                    <Spin />
                  </div>
                }
              >
                <InterfaceConfigWorkspace
                  key={requirementId}
                  embedded
                  requirementId={requirementId}
                  projectId={projectId}
                  actorId={actorId}
                  open={open && activeTab === 'match'}
                  onClose={onClose}
                  inspectorContainer={inspectorContainer}
                  inspectorActionContainer={inspectorActionContainer}
                  chooseConnection={chooseConnection}
                  onOpenExtraction={onOpenExtraction}
                  onRecordExtraction={onRecordExtraction}
                />
              </Suspense>
            )}
          </div>
        </div>
      </GenerationArtifactFrame>
    </>
  )
}
