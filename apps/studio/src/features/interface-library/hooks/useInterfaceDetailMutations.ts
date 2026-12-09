import { useMutation, useMutationState, useQueryClient } from '@tanstack/react-query'
import { useRef, type Dispatch, type MutableRefObject, type SetStateAction } from 'react'
import type { NavigateFunction } from 'react-router-dom'
import { message } from '@/shared/utils/feedback'
import { getErrorMessage } from '@/utils/format'
import { interfaceLibraryApi } from '../api/interfaceLibrary.api'
import type { ApiInterface } from '../types'
import { buildPayload, jsonTextsOf, type JsonTexts } from '../utils/interfaceDetailForm'
import {
  INTERFACE_DELETE_MUTATION_KEY,
  INTERFACE_MUTATION_PREFIX,
  INTERFACE_SAVE_MUTATION_KEY,
  hasPendingInterfaceWrite,
  interfaceTargetKey,
  isConfirmedSnapshotPendingApply,
  isStaleVersion,
  matchesForeignPendingWrite,
  matchesPendingDelete,
  matchesPendingSave,
  mergeAppliedVersion,
  pickNewerInterfaceSnapshot,
  serializeInterfaceWrite,
  type DeleteInterfaceVariables,
  type InterfaceEditSession,
  type SaveInterfaceVariables,
} from '../utils/interfaceWriteCoordinator'

export type { DeleteInterfaceVariables, InterfaceEditSession, SaveInterfaceVariables }

type SaveEditorSetters = {
  setDraft: Dispatch<SetStateAction<ApiInterface | null>>
  setAppliedSnapshot: Dispatch<SetStateAction<ApiInterface | null>>
  setTagsText: Dispatch<SetStateAction<string>>
  setJsonTexts: Dispatch<SetStateAction<JsonTexts>>
  setDirty: Dispatch<SetStateAction<boolean>>
  navigate: NavigateFunction
}

function syncEditorWithConfirmedSnapshot(
  current: InterfaceEditSession,
  variables: SaveInterfaceVariables,
  confirmedSnapshot: ApiInterface,
  setters: SaveEditorSetters,
) {
  if (!current.mounted || current.routeKey !== variables.routeKey || current.sessionId !== variables.sessionId) {
    return
  }
  if (current.editVersion !== variables.editVersion) {
    current.appliedVersion = mergeAppliedVersion(current.appliedVersion, confirmedSnapshot.version)
    return
  }
  if (isStaleVersion(confirmedSnapshot.version, current.appliedVersion)) {
    return
  }
  current.dirty = false
  current.appliedVersion = mergeAppliedVersion(current.appliedVersion, confirmedSnapshot.version)
  current.appliedSnapshot = confirmedSnapshot
  setters.setDraft(confirmedSnapshot)
  setters.setAppliedSnapshot(confirmedSnapshot)
  setters.setTagsText(confirmedSnapshot.tags.join(', '))
  setters.setJsonTexts(jsonTextsOf(confirmedSnapshot))
  setters.setDirty(false)
  if (variables.kind === 'create') {
    setters.navigate(`/asset-library/interfaces/${confirmedSnapshot.interfaceId}`, { replace: true })
  }
}

function buildSaveVariables({
  draft,
  isCreate,
  interfaceId,
  interfaceInActiveProject,
  tagsText,
  jsonTexts,
  saveId,
  mountId,
  routeKey,
  projectId,
  session,
}: {
  draft: ApiInterface | null
  isCreate: boolean
  interfaceId: string | undefined
  interfaceInActiveProject: boolean
  tagsText: string
  jsonTexts: JsonTexts
  saveId: number
  mountId: number
  routeKey: string
  projectId: string
  session: InterfaceEditSession
}): SaveInterfaceVariables {
  if (!draft) throw new Error('接口尚未加载')
  if (!isCreate && draft.interfaceId !== interfaceId) throw new Error('接口正在切换，请稍候再保存')
  if (!interfaceInActiveProject) throw new Error('接口不属于当前项目')
  const payload = buildPayload(draft, tagsText, jsonTexts)
  const base = {
    saveId,
    mountId,
    routeKey,
    projectId,
    sessionId: session.sessionId,
    editVersion: session.editVersion,
    payload,
  }
  if (isCreate) {
    if (!draft.softwareRepositoryId) throw new Error('请选择所属软件仓库')
    return { ...base, kind: 'create', softwareRepositoryId: draft.softwareRepositoryId }
  }
  return { ...base, kind: 'update', interfaceId: draft.interfaceId }
}

type UseInterfaceDetailMutationsParams = SaveEditorSetters & {
  mountId: number
  routeKey: string
  sessionId: number
  projectId: string
  interfaceId: string | undefined
  isCreate: boolean
  draft: ApiInterface | null
  tagsText: string
  jsonTexts: JsonTexts
  interfaceInActiveProject: boolean
  activeSessionRef: MutableRefObject<InterfaceEditSession>
}

export function useInterfaceDetailMutations(params: UseInterfaceDetailMutationsParams) {
  const {
    mountId, routeKey, sessionId, projectId, interfaceId, isCreate, draft, tagsText, jsonTexts,
    interfaceInActiveProject, activeSessionRef, setDraft, setAppliedSnapshot, setTagsText, setJsonTexts, setDirty, navigate,
  } = params
  const queryClient = useQueryClient()
  const pendingSaveIdRef = useRef(0)

  const pendingMutations = useMutationState({
    filters: { mutationKey: INTERFACE_MUTATION_PREFIX, status: 'pending' },
    select: mutation => ({
      kind: mutation.options.mutationKey?.[1],
      variables: mutation.state.variables,
    }),
  })

  const saveMutation = useMutation({
    mutationKey: INTERFACE_SAVE_MUTATION_KEY,
    mutationFn: async (variables: SaveInterfaceVariables) => {
      if (variables.kind === 'create') {
        return interfaceLibraryApi.createApiInterface(variables.softwareRepositoryId, variables.payload)
      }
      return serializeInterfaceWrite(
        queryClient,
        interfaceTargetKey(variables.projectId, variables.interfaceId),
        () => interfaceLibraryApi.updateApiInterface(variables.interfaceId, variables.payload),
      )
    },
    onSuccess: async (data, variables) => {
      const detailKey = ['apiInterface', variables.projectId, data.interfaceId] as const
      await queryClient.cancelQueries({ queryKey: detailKey, exact: true })
      let confirmedSnapshot = data
      queryClient.setQueryData<ApiInterface>(detailKey, current => {
        confirmedSnapshot = pickNewerInterfaceSnapshot(data, current)
        return confirmedSnapshot
      })
      queryClient.invalidateQueries({ queryKey: ['apiInterfaces'] })
      queryClient.invalidateQueries({ queryKey: ['softwareRepositories', variables.projectId] })
      message.success(variables.kind === 'create' ? '接口已创建' : '接口已保存')
      syncEditorWithConfirmedSnapshot(activeSessionRef.current, variables, confirmedSnapshot, {
        setDraft, setAppliedSnapshot, setTagsText, setJsonTexts, setDirty, navigate,
      })
    },
    onError: error => message.error(getErrorMessage(error)),
  })

  const deleteMutation = useMutation({
    mutationKey: INTERFACE_DELETE_MUTATION_KEY,
    mutationFn: async (variables: DeleteInterfaceVariables) => {
      await serializeInterfaceWrite(
        queryClient,
        interfaceTargetKey(variables.projectId, variables.interfaceId),
        () => interfaceLibraryApi.deleteApiInterface(variables.interfaceId),
      )
    },
    onSuccess: async (_result, variables) => {
      const detailKey = ['apiInterface', variables.projectId, variables.interfaceId] as const
      message.success('接口已删除')
      await queryClient.cancelQueries({ queryKey: detailKey, exact: true })
      queryClient.removeQueries({ queryKey: detailKey, exact: true })
      queryClient.invalidateQueries({ queryKey: ['apiInterfaces'] })
      queryClient.invalidateQueries({ queryKey: ['softwareRepositories', variables.projectId] })
      const current = activeSessionRef.current
      if (current.mounted && current.routeKey === variables.routeKey && current.sessionId === variables.sessionId) {
        navigate('/asset-library?tab=interfaces')
      }
    },
    onError: error => message.error(getErrorMessage(error)),
  })

  const targetContext = { isCreate, routeKey, mountId, sessionId, projectId, interfaceId }
  const isSaving = pendingMutations.some(
    item => item.kind === 'save' && matchesPendingSave(item.variables, targetContext),
  )
  const isDeleting = pendingMutations.some(
    item => item.kind === 'delete' && matchesPendingDelete(item.variables, targetContext),
  )
  const isForeignWritePending = pendingMutations.some(
    item => matchesForeignPendingWrite(item.kind, item.variables, targetContext),
  )
  const isTargetBusy = isSaving || isDeleting

  function submitSave() {
    try {
      const liveSession = activeSessionRef.current
      const pendingContext = {
        isCreate,
        routeKey,
        mountId,
        sessionId: liveSession.sessionId,
        projectId,
        interfaceId: isCreate ? undefined : draft?.interfaceId,
      }
      if (hasPendingInterfaceWrite(queryClient, pendingContext)) return
      const cachedSnapshot = isCreate
        ? undefined
        : queryClient.getQueryData<ApiInterface>(['apiInterface', projectId, interfaceId])
      if (
        isConfirmedSnapshotPendingApply({
          isCreate,
          dirty: liveSession.dirty,
          interfaceId,
          confirmedSnapshot: cachedSnapshot,
          appliedSnapshot: liveSession.appliedSnapshot,
        })
      ) {
        return
      }
      const variables = buildSaveVariables({
        draft, isCreate, interfaceId, interfaceInActiveProject, tagsText, jsonTexts,
        saveId: ++pendingSaveIdRef.current, mountId, routeKey, projectId, session: liveSession,
      })
      saveMutation.mutate(variables)
    } catch (error) {
      message.error(getErrorMessage(error))
    }
  }

  return {
    isSaving,
    isDeleting,
    isTargetBusy,
    isForeignWritePending,
    saveMutation,
    submitSave,
    deleteMutation,
  }
}
