import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, Button, Empty, Form, Spin } from 'antd'
import dayjs from 'dayjs'
import { lazy, Suspense, useEffect, useMemo, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { ProjectActionButton } from '@/domain/projects/components/ProjectActionButton'
import { useActiveProject } from '@/domain/projects/hooks/useActiveProject'
import { useProjectAccess } from '@/domain/projects/hooks/useProjectAccess'
import { useSprintBoundaryRefresh } from '@/domain/projects/hooks/useSprintBoundaryRefresh'
import { useSprintFilter } from '@/domain/projects/hooks/useSprintFilter'
import { useWorkbenchStore } from '@/domain/projects/store/workbench.store'
import { RequirementCodeBindingModal } from '@/features/base-services/components/RequirementCodeBindingModal'
import { refreshRequirementAfterEdit } from '@/features/requirements/api/requirementEditCache'
import type { RequirementListItem } from '@/features/requirements/types'
import { RequirementDrawer, type RequirementFormValues } from '@/features/requirements/components/RequirementDrawer'
import { normalizeRequirementDocumentType } from '@/features/requirements/utils/requirementDocument'
import { api, listItems, listTotal, type Sprint } from '@/services/api'
import { ActionButton } from '@/shared/components/ActionButton'
import { ListEmptyState } from '@/shared/components/ListEmptyState'
import { ListPagination } from '@/shared/components/ListPagination'
import { ListSurface } from '@/shared/components/ListSurface'
import '@/shared/styles/list-table.css'
import '@/shared/styles/surface-tokens.css'
import { message } from '@/shared/utils/feedback'
import { DEFAULT_PAGE_SIZE } from '@/shared/utils/pagination'
import {
  getErrorMessage,
  normalizeRequirementId,
  normalizeSprintId,
  pickEndTime,
  pickStartTime,
} from '@/utils/format'
import {
  buildRequirementMetadataUpdatePayload,
  buildSprintCreatePayload,
  buildSprintUpdatePayload,
} from '@/utils/updatePayload'
import { RequirementCards } from '../components/RequirementCards'
import { RequirementRowActions } from '../components/RequirementRowActions'
import { SprintDrawer } from '../components/SprintDrawer'
import { SprintTimelineSidebar } from '../components/SprintTimelineSidebar'
import { SprintWorkspaceToolbar, type SprintWorkspaceView } from '../components/SprintWorkspaceToolbar'
import projectsOverviewStyles from '../styles/sprint-overview.module.css'
import {
  sprintWorkspaceLayoutClass,
  sprintWorkspaceLayoutCollapsedClass,
} from '../utils/sprintSurfaceClasses'

const SprintEmbeddedDashboard = lazy(() =>
  import('../components/SprintEmbeddedDashboard').then(({ SprintEmbeddedDashboard }) => ({ default: SprintEmbeddedDashboard })),
)

type RequirementViewState = {
  projectId?: string
  sprintId?: string
  page: number
}

function toPickerValue(value?: string) {
  if (!value) return undefined
  const parsed = dayjs(value)
  return parsed.isValid() ? parsed : undefined
}

function buildRequirementFormDefaults(requirement: RequirementListItem | undefined, defaultSprintId: string | undefined): RequirementFormValues {
  const documentType = normalizeRequirementDocumentType(requirement?.documentType) ?? 'richtext'
  if (requirement) {
    return {
      sprintId: requirement.sprintId ?? '', name: requirement.name, documentType, documentContent: '', file: undefined,
      documentFileName: requirement.documentFilename, documentFilename: requirement.documentFilename, documentDownloadUrl: requirement.documentDownloadUrl,
    }
  }
  return {
    sprintId: defaultSprintId, name: '', documentType: 'richtext', documentContent: '', file: undefined,
    documentFileName: undefined, documentFilename: undefined, documentDownloadUrl: undefined,
  }
}

export function ProjectsPage() {
  const { can } = useProjectAccess()
  const queryClient = useQueryClient()
  const openProjectModal = useWorkbenchStore(state => state.openProjectModal)
  const [sprintDrawerOpen, setSprintDrawerOpen] = useState(false)
  const [editingSprint, setEditingSprint] = useState<Sprint | null>(null)
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false)
  const [requirementDrawerOpen, setRequirementDrawerOpen] = useState(false)
  const [editingRequirement, setEditingRequirement] = useState<RequirementListItem | null>(null)
  const [requirementDocumentError, setRequirementDocumentError] = useState<string | undefined>()
  const [requirementDocumentLoading, setRequirementDocumentLoading] = useState(false)
  const [searchParams, setSearchParams] = useSearchParams()
  const activeView: SprintWorkspaceView = searchParams.get('view') === 'metrics' ? 'metrics' : 'requirements'
  const [codeBindingRequirement, setCodeBindingRequirement] = useState<RequirementListItem | null>(null)
  const [requirementView, setRequirementView] = useState<RequirementViewState>({ page: 1 })
  const [requirementPageSize, setRequirementPageSize] = useState(DEFAULT_PAGE_SIZE)
  const [sprintForm] = Form.useForm()
  const [requirementForm] = Form.useForm<RequirementFormValues>()
  const requirementEditHydrationSeq = useRef(0)
  const originalDocumentContent = useRef<string | undefined>(undefined)
  const { activeProjectId, projects, projectsQuery } = useActiveProject()

  function updateWorkspaceParams(patch: { sprint?: string | null; view?: SprintWorkspaceView }) {
    const next = new URLSearchParams(searchParams)
    next.delete('board')
    if ('sprint' in patch) {
      if (patch.sprint) next.set('sprint', patch.sprint)
      else next.delete('sprint')
    }
    if ('view' in patch) {
      if (patch.view === 'metrics') next.set('view', 'metrics')
      else next.delete('view')
    }
    setSearchParams(next)
  }

  const sprintParam = searchParams.get('sprint') ?? undefined
  const sprintFilter = useSprintFilter(activeProjectId, {
    controller: {
      value: sprintParam,
      onChange: (sprintId) => updateWorkspaceParams({ sprint: sprintId ?? null }),
    },
  })
  const { sprints, sprintsQuery, selectedSprintId, filterOptions: sprintOptions } = sprintFilter
  const selectedSprint = useMemo(
    () => sprints.find(sprint => normalizeSprintId(sprint) === selectedSprintId),
    [selectedSprintId, sprints],
  )
  const requirementPage = requirementView.projectId === activeProjectId && requirementView.sprintId === selectedSprintId
    ? requirementView.page
    : 1

  useEffect(() => {
    setRequirementView({ projectId: activeProjectId, sprintId: selectedSprintId, page: 1 })
  }, [activeProjectId, selectedSprintId])

  useSprintBoundaryRefresh({ sprints, enabled: Boolean(activeProjectId), refresh: sprintsQuery.refetch })

  const canLoadRequirements = Boolean(activeProjectId && selectedSprintId) && sprintsQuery.isSuccess && activeView === 'requirements'
  const requirementsQuery = useQuery({
    queryKey: ['requirementsPool', activeProjectId, selectedSprintId, requirementPage, requirementPageSize],
    queryFn: () => api.getProjectRequirements(activeProjectId!, {
      page: requirementPage,
      pageSize: requirementPageSize,
      sprintId: selectedSprintId,
    }),
    enabled: canLoadRequirements,
  })
  const requirements = listItems(requirementsQuery.data)
  const activeRequirementTotal = requirementsQuery.isSuccess
    ? listTotal(requirementsQuery.data)
    : selectedSprint?.requirementCount

  const saveSprintMutation = useMutation({
    mutationFn: (values: Parameters<typeof buildSprintCreatePayload>[0]) => {
      if (editingSprint) {
        return api.updateSprint(normalizeSprintId(editingSprint), buildSprintUpdatePayload(editingSprint, values))
      }
      return api.createSprint(activeProjectId!, buildSprintCreatePayload(values))
    },
    onSuccess: (createdOrUpdated) => {
      const createdId = !editingSprint && createdOrUpdated ? normalizeSprintId(createdOrUpdated) : ''
      message.success(editingSprint ? '迭代已更新' : '迭代已创建')
      closeSprintDrawer()
      queryClient.invalidateQueries({ queryKey: ['sprints', activeProjectId] })
      queryClient.invalidateQueries({ queryKey: ['requirementsPool', activeProjectId] })
      if (createdId) updateWorkspaceParams({ sprint: createdId, view: 'requirements' })
    },
  })

  const deleteSprintMutation = useMutation({
    mutationFn: api.deleteSprint,
    onSuccess: (_data, deletedId) => {
      message.success('迭代已删除')
      if (deletedId === selectedSprintId) updateWorkspaceParams({ sprint: null })
      queryClient.invalidateQueries({ queryKey: ['sprints', activeProjectId] })
      queryClient.invalidateQueries({ queryKey: ['requirementsPool', activeProjectId] })
    },
  })

  const saveRequirementMutation = useMutation({
    mutationFn: async (values: RequirementFormValues) => {
      if (editingRequirement) {
        const requirementId = normalizeRequirementId(editingRequirement)
        const metadataPayload = buildRequirementMetadataUpdatePayload(editingRequirement, values)
        const normalizedDocumentType = normalizeRequirementDocumentType(values.documentType)

        const replaceRichText = normalizedDocumentType === 'richtext' && (
          editingRequirement.documentType !== 'richtext' || values.documentContent !== originalDocumentContent.current
        )
        const documentReplaced = replaceRichText || Boolean(values.file)
        if (documentReplaced) {
          await api.replaceRequirementDocument(requirementId, {
            ...metadataPayload, documentType: normalizedDocumentType, file: values.file,
            documentContent: values.documentContent, onUploadProgress: values.onUploadProgress,
          })
        } else if (Object.keys(metadataPayload).length > 0) {
          await api.updateRequirement(requirementId, metadataPayload)
        }
        return { requirementId, documentReplaced, projectId: activeProjectId }
      }

      await api.createRequirement(values.sprintId!, {
        name: values.name,
        documentType: normalizeRequirementDocumentType(values.documentType) ?? 'richtext',
        documentContent: values.file ? undefined : values.documentContent,
        file: values.file,
        onUploadProgress: values.onUploadProgress,
      })
      return { projectId: activeProjectId }
    },
    onSuccess: async ({ requirementId, documentReplaced, projectId }) => {
      if (requirementId) await refreshRequirementAfterEdit(queryClient, requirementId, documentReplaced, projectId)
      else void queryClient.invalidateQueries({ queryKey: ['requirementsPool', projectId] })
      void queryClient.invalidateQueries({ queryKey: ['sprints', projectId] })
      message.success(requirementId ? '需求已更新' : '需求已创建')
      closeRequirementDrawer()
    },
  })

  const deleteRequirementMutation = useMutation({
    mutationFn: api.deleteRequirement,
    onSuccess: () => {
      message.success('需求已删除')
      queryClient.invalidateQueries({ queryKey: ['requirementsPool', activeProjectId] })
      queryClient.invalidateQueries({ queryKey: ['sprints', activeProjectId] })
    },
  })

  function openSprintDrawer(sprint?: Sprint) {
    setEditingSprint(sprint ?? null)
    sprintForm.setFieldsValue(
      sprint
        ? {
            name: sprint.name,
            description: sprint.description,
            startTime: toPickerValue(pickStartTime(sprint)),
            endTime: toPickerValue(pickEndTime(sprint)),
          }
        : { name: '', description: '', startTime: undefined, endTime: undefined },
    )
    setSprintDrawerOpen(true)
  }

  function closeSprintDrawer() {
    setSprintDrawerOpen(false)
    setEditingSprint(null)
    sprintForm.resetFields()
  }

  async function hydrateRequirementRichTextDocument(requirement: RequirementListItem, sequence: number) {
    setRequirementDocumentLoading(true)
    try {
      const response = await api.downloadRequirementDocument(normalizeRequirementId(requirement))
      const documentContent = await response.blob.text()
      if (requirementEditHydrationSeq.current !== sequence) return
      originalDocumentContent.current = documentContent.trim()
      requirementForm.setFieldValue('documentContent', documentContent)
      void requirementForm.validateFields(['documentContent'])
    } catch (loadError) {
      if (requirementEditHydrationSeq.current !== sequence) return
      setRequirementDocumentError(`需求正文加载失败：${getErrorMessage(loadError)}`)
    } finally {
      if (requirementEditHydrationSeq.current === sequence) setRequirementDocumentLoading(false)
    }
  }

  function openRequirementDrawer(requirement?: RequirementListItem) {
    const sequence = requirementEditHydrationSeq.current + 1
    requirementEditHydrationSeq.current = sequence
    originalDocumentContent.current = undefined
    const defaults = buildRequirementFormDefaults(requirement, selectedSprintId ?? sprintOptions[0]?.value)
    setRequirementDocumentError(undefined)
    setEditingRequirement(requirement ?? null)
    requirementForm.setFieldsValue(defaults)
    setRequirementDrawerOpen(true)
    if (requirement && defaults.documentType === 'richtext') void hydrateRequirementRichTextDocument(requirement, sequence)
    else setRequirementDocumentLoading(false)
  }

  function closeRequirementDrawer() {
    requirementEditHydrationSeq.current += 1
    setRequirementDocumentLoading(false)
    setRequirementDrawerOpen(false)
    setEditingRequirement(null)
    requirementForm.resetFields()
  }

  const renderRequirementActions = (requirement: RequirementListItem) => (
    <RequirementRowActions
      name={requirement.name}
      canWrite={can('write')}
      deleting={deleteRequirementMutation.isPending && deleteRequirementMutation.variables === normalizeRequirementId(requirement)}
      onEdit={() => openRequirementDrawer(requirement)}
      onCodeBind={() => setCodeBindingRequirement(requirement)}
      onDelete={() => deleteRequirementMutation.mutateAsync(normalizeRequirementId(requirement))}
    />
  )
  const refreshRequirements = () => {
    void sprintsQuery.refetch()
    if (canLoadRequirements) void requirementsQuery.refetch()
  }
  const workspaceLayoutClass = sidebarCollapsed ? sprintWorkspaceLayoutCollapsedClass : sprintWorkspaceLayoutClass

  return (
    <div className={`workbench-page project-overview-page requirements-page tp-list-surface tp-surface flex min-h-0 flex-1 flex-col px-[var(--app-page-gutter)] pt-3 pb-4 ${projectsOverviewStyles.root}`}>
      {projectsQuery.error ? <Alert showIcon type="error" title={getErrorMessage(projectsQuery.error)} /> : null}

      {!projectsQuery.isLoading && projects.length === 0 ? (
        <div className="workbench-empty mx-[var(--app-page-gutter)] my-6 grid min-h-[320px] place-items-center rounded-md border border-[var(--app-shell-border)] bg-[var(--app-surface)]">
          <Empty description="暂无项目，请先新建项目">
            <ActionButton type="primary" className="action-btn-create" operation="create" onClick={() => openProjectModal()}>
              新建项目
            </ActionButton>
          </Empty>
        </div>
      ) : (
        <div className={workspaceLayoutClass}>
          <SprintTimelineSidebar
            sprints={sprints}
            selectedSprintId={selectedSprintId}
            activeRequirementTotal={activeRequirementTotal}
            collapsed={sidebarCollapsed}
            loading={sprintsQuery.isLoading}
            error={sprintsQuery.error}
            deletingId={deleteSprintMutation.isPending ? deleteSprintMutation.variables : undefined}
            onToggleCollapse={() => setSidebarCollapsed(prev => !prev)}
            onSelectSprint={id => sprintFilter.selectSprint(id)}
            onCreateSprint={() => openSprintDrawer()}
            onEditSprint={openSprintDrawer}
            onDeleteSprint={id => deleteSprintMutation.mutate(id)}
            onRetry={() => { void sprintsQuery.refetch() }}
          />

          {activeView === 'metrics' && selectedSprint && activeProjectId && selectedSprintId ? (
            <Suspense fallback={<section className="tp-board tp-list-panel grid min-h-0 min-w-0 place-items-center"><Spin /></section>}>
              <SprintEmbeddedDashboard
                projectId={activeProjectId}
                sprintId={selectedSprintId}
                sprint={selectedSprint}
                requirementTotal={activeRequirementTotal ?? 0}
                onChangeView={view => updateWorkspaceParams({ view })}
              />
            </Suspense>
          ) : (
            <ListSurface
              className="requirements-list-panel min-h-0 min-w-0"
              scrollClassName="requirements-list-scroll"
              toolbar={
                <SprintWorkspaceToolbar
                  sprint={selectedSprint}
                  activeView="requirements"
                  requirementTotal={activeRequirementTotal ?? 0}
                  onChangeView={view => updateWorkspaceParams({ view })}
                  actions={
                    <>
                      <ActionButton operation="refresh" loading={requirementsQuery.isFetching || sprintsQuery.isFetching} onClick={refreshRequirements}>
                        刷新
                      </ActionButton>
                      <ProjectActionButton action="write" type="primary" operation="create" disabled={!selectedSprint} onClick={() => openRequirementDrawer()}>
                        新建需求
                      </ProjectActionButton>
                    </>
                  }
                />
              }
              notices={
                <>
                  {sprintsQuery.error ? <Alert showIcon type="error" title={getErrorMessage(sprintsQuery.error)} action={<Button onClick={refreshRequirements}>重试读取</Button>} /> : null}
                  {requirementsQuery.error ? <Alert showIcon type="error" title={getErrorMessage(requirementsQuery.error)} action={<Button onClick={refreshRequirements}>重试读取</Button>} /> : null}
                </>
              }
              footer={
                <ListPagination
                  loading={requirementsQuery.isFetching || requirementsQuery.isError}
                  current={requirementPage}
                  pageSize={requirementPageSize}
                  total={listTotal(requirementsQuery.data)}
                  onChange={(page, pageSize) => {
                    setRequirementView({ projectId: activeProjectId, sprintId: selectedSprintId, page })
                    setRequirementPageSize(pageSize)
                  }}
                />
              }
            >
              {sprintsQuery.isLoading || (Boolean(selectedSprintId) && requirementsQuery.isLoading) ? (
                <ListEmptyState description="需求加载中..." image={Empty.PRESENTED_IMAGE_SIMPLE} />
              ) : null}
              {!sprintsQuery.isLoading && !sprintsQuery.error && sprints.length === 0 ? (
                <ListEmptyState description="请先创建迭代，再添加需求">
                  <ProjectActionButton action="write" type="primary" operation="create" onClick={() => openSprintDrawer()}>
                    新建迭代
                  </ProjectActionButton>
                </ListEmptyState>
              ) : null}
              {!sprintsQuery.isLoading && !requirementsQuery.isLoading && !requirementsQuery.error && sprints.length > 0 && requirements.length === 0 ? (
                <ListEmptyState description="当前迭代下暂无需求">
                  <ProjectActionButton action="write" type="primary" operation="create" onClick={() => openRequirementDrawer()}>
                    新建需求
                  </ProjectActionButton>
                </ListEmptyState>
              ) : null}
              {!sprintsQuery.isLoading && !requirementsQuery.isLoading && requirements.length > 0 ? (
                <RequirementCards requirements={requirements} renderActions={renderRequirementActions} />
              ) : null}
            </ListSurface>
          )}
        </div>
      )}

      <SprintDrawer
        title={editingSprint ? '编辑迭代' : '新建迭代'}
        open={sprintDrawerOpen}
        form={sprintForm}
        loading={saveSprintMutation.isPending}
        error={saveSprintMutation.error}
        onClose={closeSprintDrawer}
        onFinish={values => saveSprintMutation.mutate(values)}
      />

      <RequirementDrawer
        title={editingRequirement ? '编辑需求' : '新建需求'}
        open={requirementDrawerOpen}
        form={requirementForm}
        loading={saveRequirementMutation.isPending}
        error={saveRequirementMutation.error}
        documentLoading={requirementDocumentLoading}
        documentError={requirementDocumentError}
        onDocumentTypeChange={() => {
          requirementEditHydrationSeq.current += 1
          setRequirementDocumentLoading(false)
          setRequirementDocumentError(undefined)
          saveRequirementMutation.reset()
        }}
        projectId={activeProjectId}
        mode={editingRequirement ? 'edit' : 'create'}
        sprintOptions={editingRequirement ? undefined : sprintOptions}
        onClose={closeRequirementDrawer}
        onFinish={values => saveRequirementMutation.mutate(values)}
      />

      {codeBindingRequirement && activeProjectId ? (
        <RequirementCodeBindingModal
          open
          onClose={() => setCodeBindingRequirement(null)}
          projectId={activeProjectId}
          requirementId={normalizeRequirementId(codeBindingRequirement)}
          requirementName={codeBindingRequirement.name}
        />
      ) : null}
    </div>
  )
}
