import { Alert, Button, Skeleton, Tag } from 'antd'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { lazy, Suspense, useEffectEvent, useLayoutEffect, useMemo, useRef, useState, type ComponentProps } from 'react'
import { ApiError } from '@/shared/api/request'
import { getErrorMessage } from '@/utils/format'
import type { ExtractionTarget } from '../api/apiInterfaceMatch.api'
import { requirementDesignApi } from '../api/requirementDesign.api'
import type { GenerationChainStage } from '../api/generationChain.api'
import type { RepositoryProfileCandidateView } from '../types'
import { formatProfileConfidence, repositoryRoleMeta } from '../utils/repositoryProfileDisplay'
import { RequirementDesignConfigurationModal } from './RequirementDesignConfigurationModal'
import type { ApiSuggestedRepository } from './ApiInterfaceSelector'
import { useInterfaceConfigCurrent } from '../hooks/useInterfaceConfig'

const ApiInterfaceMatchModal = lazy(() => import('./ApiInterfaceMatchModal').then(module => ({ default: module.ApiInterfaceMatchModal })))

const backendRoles = new Set(['backend', 'fullstack'])

/** 旧服务端或未切换的需求继续使用原入口；已采用的统一版本可在停用后读取。 */
export function ApiConfigurationSource({ onOpenConfig, ...props }: ComponentProps<typeof ApiGenerationSourcePanel> & { onOpenConfig: () => void }) {
  const [legacy, setLegacy] = useState(false)
  const config = useInterfaceConfigCurrent(props.requirementId, !legacy)
  // 查询可能同时有缓存的成功状态和正在进行的入口读取。
  const status = config.isFetchedAfterMount && config.fetchStatus === 'idle' ? config.status : 'pending'
  const useUnifiedConfig = status === 'success' && Boolean(config.data?.capabilities?.unifiedEnabled || config.data?.candidateId)
  const useLegacySource = status === 'success' || status === 'error' && config.error instanceof ApiError && config.error.status === 404
  const openConfig = useEffectEvent(onOpenConfig)
  useLayoutEffect(() => {
    if (legacy) return
    if (useUnifiedConfig) openConfig()
    else if (useLegacySource) setLegacy(true)
  }, [legacy, useUnifiedConfig, useLegacySource])
  if (legacy) return <ApiGenerationSourcePanel {...props} />
  if (useUnifiedConfig) return null
  if (status === 'error') return <Alert type="error" showIcon title="接口配置读取失败"
    action={<Button onClick={() => void config.refetch()}>重试读取</Button>} />
  return <Skeleton paragraph={false} />
}

/** 维护 API 测试当前选择的接口；接口来自接口库，仓库画像只提供后端仓库建议。 */
export function ApiGenerationSourcePanel({
  actorId, requirementId,
  projectId,
  taskId,
  canWrite,
  busy,
  profileCandidate,
  profileLoading = false,
  onOpenProfile,
  materialStage,
  extractionStage,
  onOpenStage,
  onSaved,
}: {
  actorId?: string; requirementId: string
  projectId: string
  taskId?: string
  canWrite: boolean
  busy: boolean
  profileCandidate?: RepositoryProfileCandidateView | null
  profileLoading?: boolean
  onOpenProfile?: () => void
  materialStage?: GenerationChainStage
  extractionStage?: GenerationChainStage
  onOpenStage?: (kind: 'api' | 'requirement_analysis', stage: GenerationChainStage, origin?: HTMLElement, target?: ExtractionTarget) => void
  onSaved: () => void
}) {
  const [open, setOpen] = useState(false)
  const [matchOpen, setMatchOpen] = useState(false)
  const matchEntry = useRef<HTMLButtonElement>(null)
  const client = useQueryClient()
  const design = useQuery({
    queryKey: ['requirementDesignOverview', requirementId],
    queryFn: () => requirementDesignApi.overview(requirementId),
    enabled: Boolean(requirementId),
    retry: false,
  })
  const designTasks = design.data?.tasks ?? []
  const apiTask = designTasks.find(task => task.kind === 'api' && task.taskId === taskId)
    ?? designTasks.find(task => task.kind === 'api')
  const count = apiTask?.interfaceIds?.length ?? 0
  const backendRepositories = useMemo(
    () =>
      (profileCandidate?.profile?.repositories ?? []).filter(repository =>
        backendRoles.has(repository.role),
      ),
    [profileCandidate],
  )
  const recommendedRepositoryId = useMemo(
    () =>
      [...backendRepositories].sort(
        (left, right) => (right.confidence || 0) - (left.confidence || 0),
      )[0]?.repositoryId,
    [backendRepositories],
  )
  const suggestedRepositories: ApiSuggestedRepository[] = useMemo(
    () =>
      backendRepositories.map(repository => ({
        gitRepositoryId: repository.repositoryId,
        pathWithNamespace: repository.pathWithNamespace,
      })),
    [backendRepositories],
  )
  return (
    <>
      <SuggestedRepositories repositories={backendRepositories} recommendedId={recommendedRepositoryId}
        candidate={profileCandidate} loading={profileLoading} onOpenProfile={onOpenProfile} />
      <section className="gc-inspector-section gc-inspector-source" aria-label="API 测试接口">
        <h3>接口来源</h3>
        <p>
          {design.isFetching
            ? '正在读取接口'
            : count
              ? `已选择 ${count} 个接口`
              : '尚未选择接口'}
        </p>
        {canWrite || count ? (
          <Button
            size="small"
            disabled={design.isFetching || Boolean(design.error) || (canWrite && busy)}
            onClick={() => setOpen(true)}
          >
            {canWrite ? (count ? '查看 / 修改接口' : '选择接口') : '查看接口'}
          </Button>
        ) : null}
        <Button ref={matchEntry} size="small" onClick={() => setMatchOpen(true)}>接口匹配</Button>
        {matchOpen ? <Suspense fallback={<Skeleton paragraph={false} />}><ApiInterfaceMatchModal key={actorId} actorId={actorId} requirementId={requirementId} projectId={projectId}
          canWrite={canWrite} busy={busy} failureAttemptId={extractionStage?.failureRunId}
          onClose={() => { setMatchOpen(false); requestAnimationFrame(() => matchEntry.current?.focus()) }}
          onManual={canWrite && !busy ? () => { setMatchOpen(false); setOpen(true) } : undefined}
          onOpenProfile={onOpenProfile} onOpenMaterial={materialStage && (() => onOpenStage?.('requirement_analysis', materialStage))}
          onOpenExtraction={target => {
            onSaved()
            onOpenStage?.('api', extractionStage ?? { stage: 'interface_extract', label: '接口配置提取', state: 'running', order: 0, upstreamStages: [] }, undefined, target)
          }} /></Suspense> : null}
        {design.error ? (
          <Alert
            showIcon
            type="error"
            title={getErrorMessage(design.error)}
            action={
              <Button size="small" onClick={() => void design.refetch()}>
                重试读取
              </Button>
            }
          />
        ) : null}
        <p className="gc-inspector-summary">生成时读取所选接口的最新定义。</p>
        {open ? (
          <RequirementDesignConfigurationModal
            requirementId={requirementId}
            projectId={projectId}
            kind="api"
            initialTaskId={taskId}
            readOnly={!canWrite}
            suggestedRepositories={suggestedRepositories}
            onClose={() => setOpen(false)}
            onSaved={() => {
              setOpen(false)
              void client.invalidateQueries({
                queryKey: ['requirementDesignOverview', requirementId],
              })
              onSaved()
            }}
          />
        ) : null}
      </section>
    </>
  )
}

function SuggestedRepositories({ candidate, loading, repositories, recommendedId, onOpenProfile }: {
  candidate?: RepositoryProfileCandidateView | null
  loading: boolean
  repositories: NonNullable<RepositoryProfileCandidateView['profile']>['repositories']
  recommendedId?: string
  onOpenProfile?: () => void
}) {
  return (
    <section className="gc-inspector-section gc-inspector-source" aria-label="API 测试建议后端仓库">
      <h3>建议的后端仓库</h3>
      {loading ? (
        <p className="gc-inspector-summary">正在读取仓库画像...</p>
      ) : candidate ? (
        repositories.length ? (
          <>
            <p className="gc-inspector-summary">
              来自仓库画像 {candidate.label}。建议仅用于筛选接口，生成时仍可选择其他软件仓库。
            </p>
            <ul className="api-source-repo-list m-0 grid list-none gap-1.5 p-0 min-w-0" aria-label="画像建议的后端仓库">
              {repositories.map(repository => {
                const role = repositoryRoleMeta(repository.role)
                return (
                  <li key={repository.repositoryId} className="api-source-repo grid min-w-0 gap-[3px] rounded-lg border border-[var(--app-surface-border)] bg-[var(--app-surface)] p-[8px_10px]">
                    <span className="api-source-repo-title flex min-w-0 flex-wrap items-center gap-1.5">
                      <strong className="[overflow-wrap:anywhere]">{repository.pathWithNamespace}</strong>
                      <Tag color={role.color}>{role.label}</Tag>
                      {repository.repositoryId === recommendedId ? (
                        <Tag>推荐</Tag>
                      ) : null}
                    </span>
                    <span className="api-source-repo-meta text-xs leading-normal text-[var(--app-surface-text-muted)] [overflow-wrap:anywhere]">
                      置信度 {formatProfileConfidence(repository.confidence)}
                    </span>
                    {repository.responsibilitySummary ? (
                      <span className="api-source-repo-meta text-xs leading-normal text-[var(--app-surface-text-muted)] [overflow-wrap:anywhere]">
                        {repository.responsibilitySummary}
                      </span>
                    ) : null}
                    {repository.keyPaths.length ? (
                      <span className="api-source-repo-paths text-xs leading-normal text-[var(--app-surface-text-muted)] [overflow-wrap:anywhere]">
                        {repository.keyPaths.join(' / ')}
                      </span>
                    ) : null}
                  </li>
                )
              })}
            </ul>
          </>
        ) : (
          <p className="gc-inspector-summary">
            仓库画像未识别出后端仓库；接口仍可从接口库任意选择。
          </p>
        )
      ) : (
        <p className="gc-inspector-summary">
          尚未生成仓库画像。接口仍可从接口库任意选择；生成画像后可获得后端仓库建议。
        </p>
      )}
      {!candidate && !loading && onOpenProfile ? (
        <Button type="link" size="small" onClick={onOpenProfile}>
          去生成仓库画像
        </Button>
      ) : null}
    </section>
  )
}
