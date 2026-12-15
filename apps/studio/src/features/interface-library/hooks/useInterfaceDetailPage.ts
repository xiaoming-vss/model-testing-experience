import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Modal } from 'antd'
import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { useProjectAccess } from '@/domain/projects/hooks/useProjectAccess'
import { useProjectRequirementOptions } from '@/domain/projects/hooks/useProjectRequirementOptions'
import { useWorkbenchStore } from '@/domain/projects/store/workbench.store'
import { message } from '@/shared/utils/feedback'
import { interfaceLibraryApi } from '../api/interfaceLibrary.api'
import { useSoftwareRepositoryList } from './useSoftwareRepositoryManager'
import type { ApiInterface, SoftwareRepository } from '../types'
import { blankInterface, syncPathParams } from '../utils/interfaceForm'
import {
  EMPTY_JSON_TEXTS,
  enabledCount,
  jsonTextsOf,
  type JsonTexts,
} from '../utils/interfaceDetailForm'
import { useInterfaceDetailMutations, type InterfaceEditSession } from './useInterfaceDetailMutations'
import {
  hasPendingInterfaceWrite,
  isConfirmedSnapshotPendingApply,
  isStaleVersion,
  mergeAppliedVersion,
  pickNewerInterfaceSnapshot,
} from '../utils/interfaceWriteCoordinator'
import { useInterfaceGroupActions } from './useInterfaceGroupActions'
import { useOpenInterfaceTabs } from './useOpenInterfaceTabs'
import { useSoftwareRepositoryTreeView } from './useSoftwareRepositoryTreeView'

export type InterfaceDetailTab = 'params' | 'headers' | 'body' | 'response' | 'settings'

let nextDetailMountId = 0

function createSessionState(routeKey: string, sessionId: number): InterfaceEditSession {
  return {
    routeKey,
    sessionId,
    editVersion: 0,
    dirty: false,
    mounted: true,
    appliedVersion: null,
    appliedSnapshot: null,
  }
}

function buildDetailTabs(draft: ApiInterface | null): { key: InterfaceDetailTab; label: string; count?: number }[] {
  if (!draft) return []
  return [
    { key: 'params', label: '参数', count: enabledCount(draft.pathParams) + enabledCount(draft.queryParams) },
    { key: 'headers', label: '请求头', count: enabledCount(draft.headers) },
    { key: 'body', label: '请求体', count: draft.bodyType === 'none' ? 0 : 1 },
    { key: 'response', label: '响应', count: 1 },
    { key: 'settings', label: '设置' },
  ]
}

function createInitialDraft(repositories: SoftwareRepository[], requestedRepositoryId: string) {
  const repository =
    repositories.find(item => item.softwareRepositoryId === requestedRepositoryId) ?? repositories[0]
  if (!repository) return null
  const next = blankInterface(repository.softwareRepositoryId)
  next.softwareRepositoryName = repository.name
  return next
}

async function fetchMonotonicInterface(
  queryClient: ReturnType<typeof useQueryClient>,
  queryKey: readonly ['apiInterface', string, string | undefined],
  interfaceId: string,
) {
  const fetched = await interfaceLibraryApi.getApiInterface(interfaceId)
  return pickNewerInterfaceSnapshot(fetched, queryClient.getQueryData<ApiInterface>(queryKey))
}

function applyRepositorySelection(
  previous: ApiInterface | null,
  repositories: SoftwareRepository[],
  softwareRepositoryId: string,
) {
  if (!previous) return previous
  const repository = repositories.find(item => item.softwareRepositoryId === softwareRepositoryId)
  return { ...previous, softwareRepositoryId, softwareRepositoryName: repository?.name ?? '' }
}

function requestInterfaceDelete({
  queryClient,
  draft,
  mountId,
  routeKey,
  projectId,
  sessionId,
  onDelete,
}: {
  queryClient: ReturnType<typeof useQueryClient>
  draft: ApiInterface
  mountId: number
  routeKey: string
  projectId: string
  sessionId: number
  onDelete: (target: { mountId: number; routeKey: string; projectId: string; sessionId: number; interfaceId: string }) => Promise<unknown>
}) {
  const target = { mountId, routeKey, projectId, sessionId, interfaceId: draft.interfaceId }
  const pendingContext = { isCreate: false, ...target }
  if (hasPendingInterfaceWrite(queryClient, pendingContext)) return
  Modal.confirm({
    title: '删除接口',
    content: `确定删除「${draft.name || draft.path}」吗？删除后不可恢复。`,
    okText: '删除',
    okButtonProps: { danger: true },
    cancelText: '取消',
    onOk: () => (hasPendingInterfaceWrite(queryClient, pendingContext) ? Promise.resolve() : onDelete(target)),
  })
}

function isSessionDraftBehindCache(
  queryClient: ReturnType<typeof useQueryClient>,
  detailKey: readonly ['apiInterface', string, string | undefined],
  session: InterfaceEditSession,
  isCreate: boolean,
  interfaceId: string | undefined,
) {
  return isConfirmedSnapshotPendingApply({
    isCreate,
    dirty: session.dirty,
    interfaceId,
    confirmedSnapshot: isCreate ? undefined : queryClient.getQueryData<ApiInterface>(detailKey),
    appliedSnapshot: session.appliedSnapshot,
  })
}

export function useInterfaceDetailPage() {
  const { interfaceId } = useParams<{ interfaceId: string }>()
  const isCreate = !interfaceId
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const [searchParams] = useSearchParams()
  const projectId = useWorkbenchStore(state => state.activeProjectId) ?? ''
  const { can } = useProjectAccess(projectId)
  const canWrite = can('write')
  const { allRequirements } = useProjectRequirementOptions({ activeProjectId: projectId })
  const { repositories, repositoriesQuery } = useSoftwareRepositoryList(projectId)

  const [draft, setDraft] = useState<ApiInterface | null>(null)
  const [appliedSnapshot, setAppliedSnapshot] = useState<ApiInterface | null>(null)
  const [tagsText, setTagsText] = useState('')
  const [jsonTexts, setJsonTexts] = useState<JsonTexts>(EMPTY_JSON_TEXTS)
  const [activeTab, setActiveTab] = useState<InterfaceDetailTab>('params')
  const [importOpen, setImportOpen] = useState(false)
  const [dirty, setDirty] = useState(false)
  const [sessionId, setSessionId] = useState(0)
  const [mountId] = useState(() => ++nextDetailMountId)

  const groupActions = useInterfaceGroupActions({
    draft,
    setDraft,
    setTagsText,
    projectId,
  })
  const treeView = useSoftwareRepositoryTreeView()

  const detailKey = ['apiInterface', projectId, interfaceId] as const
  const interfaceQuery = useQuery({
    queryKey: detailKey,
    queryFn: () => fetchMonotonicInterface(queryClient, detailKey, interfaceId!),
    enabled: Boolean(interfaceId),
  })
  // Reset all editable state when the route changes so a stale draft can never be saved to
  // the interface or project now shown in the URL.
  const routeKey = `${projectId}:${interfaceId ?? 'new'}`
  const activeSessionRef = useRef<InterfaceEditSession>(createSessionState(routeKey, 0))
  useEffect(() => {
    activeSessionRef.current.mounted = true
    return () => {
      activeSessionRef.current.mounted = false
      activeSessionRef.current.sessionId += 1
    }
  }, [])
  useLayoutEffect(() => {
    const nextSessionId = activeSessionRef.current.sessionId + 1
    activeSessionRef.current = createSessionState(routeKey, nextSessionId)
    setSessionId(nextSessionId)
    setDraft(null)
    setAppliedSnapshot(null)
    setTagsText('')
    setJsonTexts(EMPTY_JSON_TEXTS)
    setActiveTab('params')
    setDirty(false)
  }, [routeKey])
  useEffect(() => {
    if (isCreate || !interfaceQuery.data || interfaceQuery.data.interfaceId !== interfaceId) return
    const current = activeSessionRef.current
    if (current.routeKey !== routeKey || current.dirty) return
    const data = interfaceQuery.data
    if (isStaleVersion(data.version, current.appliedVersion)) return
    current.appliedVersion = mergeAppliedVersion(current.appliedVersion, data.version)
    current.appliedSnapshot = data
    setDraft(data)
    setAppliedSnapshot(data)
    setTagsText(data.tags.join(', '))
    setJsonTexts(jsonTextsOf(data))
    setDirty(false)
  }, [interfaceId, interfaceQuery.data, isCreate, routeKey])

  useEffect(() => {
    if (!isCreate || draft || repositoriesQuery.isLoading) return
    const next = createInitialDraft(repositories, searchParams.get('softwareRepositoryId') ?? '')
    if (!next) return
    setDraft(next)
    setDirty(false)
  }, [repositories, repositoriesQuery.isLoading, draft, isCreate, searchParams])

  const selectedRepository = repositories.find(
    repository => repository.softwareRepositoryId === draft?.softwareRepositoryId,
  )
  const interfaceInActiveProject =
    isCreate ||
    repositories.some(
      repository => repository.softwareRepositoryId === draft?.softwareRepositoryId,
    )

  const {
    isSaving, isDeleting, isTargetBusy, isForeignWritePending, saveMutation, submitSave, deleteMutation,
  } = useInterfaceDetailMutations({
    mountId, routeKey, sessionId, projectId, interfaceId, isCreate, draft, tagsText, jsonTexts,
    interfaceInActiveProject, activeSessionRef, setDraft, setAppliedSnapshot, setTagsText, setJsonTexts, setDirty, navigate,
  })

  const awaitingSnapshotApply = isConfirmedSnapshotPendingApply({
    isCreate, dirty, interfaceId, confirmedSnapshot: interfaceQuery.data, appliedSnapshot,
  })
  const draftLocked = (isCreate && isSaving) || isForeignWritePending || awaitingSnapshotApply
  const editLocked = !canWrite || draftLocked
  const saveLocked = isTargetBusy || awaitingSnapshotApply

  function isEditBlocked() {
    return draftLocked || isSessionDraftBehindCache(queryClient, detailKey, activeSessionRef.current, isCreate, interfaceId)
  }

  function markDirty() {
    activeSessionRef.current.editVersion += 1
    activeSessionRef.current.dirty = true
    setDirty(true)
  }

  function patch(patchValue: Partial<ApiInterface>) {
    if (isEditBlocked()) return
    setDraft(previous => (previous ? { ...previous, ...patchValue } : previous))
    markDirty()
  }

  function changePath(path: string) {
    if (isEditBlocked() || draft?.path === path) return
    setDraft(previous => (previous ? { ...previous, path, pathParams: syncPathParams(path, previous.pathParams) } : previous))
    markDirty()
  }

  function changeRepository(softwareRepositoryId: string) {
    if (isEditBlocked()) return
    setDraft(previous => applyRepositorySelection(previous, repositories, softwareRepositoryId))
    markDirty()
  }

  const updateTagsText: typeof setTagsText = value => { if (!isEditBlocked()) { setTagsText(value); markDirty() } }
  const updateJsonTexts: typeof setJsonTexts = value => { if (!isEditBlocked()) { setJsonTexts(value); markDirty() } }

  const { openTabs, closeTab, removeTabSilently } = useOpenInterfaceTabs({
    projectId,
    draft,
    isCreate,
    activeInterfaceId: interfaceId,
    onNavigateInterface: id => navigate(`/asset-library/interfaces/${id}`),
  })

  function confirmDelete() {
    if (!draft || isCreate) return
    if (draft.interfaceId !== interfaceId) { message.info('接口正在切换，请稍候再操作'); return }
    requestInterfaceDelete({
      queryClient, draft, mountId, routeKey, projectId,
      sessionId: activeSessionRef.current.sessionId,
      onDelete: async target => {
        const result = await deleteMutation.mutateAsync(target)
        removeTabSilently(target.interfaceId)
        return result
      },
    })
  }

  const tabs = buildDetailTabs(draft)

  return {
    interfaceId, isCreate, navigate, projectId, canWrite, allRequirements, repositories, repositoriesQuery,
    draft, dirty, tagsText, setTagsText: updateTagsText, jsonTexts, setJsonTexts: updateJsonTexts,
    activeTab, setActiveTab, importOpen, setImportOpen, interfaceQuery, selectedRepository, interfaceInActiveProject,
    editLocked, isSaving, isDeleting, isTargetBusy, saveLocked, saveMutation, submitSave, deleteMutation,
    patch, changePath, changeRepository, confirmDelete, tabs, openTabs, closeTab, treeView, ...groupActions,
  } as const
}

export type InterfaceDetailPageModel = ReturnType<typeof useInterfaceDetailPage>
