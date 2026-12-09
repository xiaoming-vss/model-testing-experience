import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useRef, useState, type Dispatch, type MutableRefObject, type SetStateAction } from 'react'
import type { NavigateFunction } from 'react-router-dom'
import { message } from '@/shared/utils/feedback'
import { getErrorMessage } from '@/utils/format'
import { interfaceLibraryApi } from '../api/interfaceLibrary.api'
import type { ApiInterface, CreateApiInterfacePayload } from '../types'
import { buildPayload, jsonTextsOf, type JsonTexts } from '../utils/interfaceDetailForm'

export type InterfaceEditSession = {
  routeKey: string
  sessionId: number
  editVersion: number
  dirty: boolean
  mounted: boolean
  appliedVersion: number | null
}

export type SaveInterfaceVariables =
  | {
      kind: 'create'
      saveId: number
      routeKey: string
      projectId: string
      sessionId: number
      editVersion: number
      softwareRepositoryId: string
      payload: CreateApiInterfacePayload
    }
  | {
      kind: 'update'
      saveId: number
      routeKey: string
      projectId: string
      sessionId: number
      editVersion: number
      interfaceId: string
      payload: CreateApiInterfacePayload
    }

export type DeleteInterfaceVariables = {
  routeKey: string
  projectId: string
  sessionId: number
  interfaceId: string
}

function isNewerOrEqualVersion(next: ApiInterface, current?: ApiInterface) {
  if (!current) return true
  if (typeof next.version !== 'number' || typeof current.version !== 'number') return true
  return next.version >= current.version
}

export function useInterfaceDetailMutations({
  routeKey,
  sessionId,
  projectId,
  interfaceId,
  isCreate,
  draft,
  tagsText,
  jsonTexts,
  interfaceInActiveProject,
  activeSessionRef,
  setDraft,
  setTagsText,
  setJsonTexts,
  setDirty,
  navigate,
}: {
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
  setDraft: Dispatch<SetStateAction<ApiInterface | null>>
  setTagsText: Dispatch<SetStateAction<string>>
  setJsonTexts: Dispatch<SetStateAction<JsonTexts>>
  setDirty: Dispatch<SetStateAction<boolean>>
  navigate: NavigateFunction
}) {
  const queryClient = useQueryClient()
  const [pendingSaves, setPendingSaves] = useState<Array<{ id: number; routeKey: string; sessionId: number }>>([])
  const pendingSaveIdRef = useRef(0)

  const saveMutation = useMutation({
    mutationFn: async (variables: SaveInterfaceVariables) => {
      if (variables.kind === 'create') {
        return interfaceLibraryApi.createApiInterface(variables.softwareRepositoryId, variables.payload)
      }
      return interfaceLibraryApi.updateApiInterface(variables.interfaceId, variables.payload)
    },
    onMutate: variables => {
      setPendingSaves(previous => [
        ...previous,
        { id: variables.saveId, routeKey: variables.routeKey, sessionId: variables.sessionId },
      ])
    },
    onSuccess: async (data, variables) => {
      const detailKey = ['apiInterface', variables.projectId, data.interfaceId] as const
      await queryClient.cancelQueries({ queryKey: detailKey, exact: true })
      queryClient.setQueryData<ApiInterface>(detailKey, current =>
        isNewerOrEqualVersion(data, current) ? data : current,
      )
      queryClient.invalidateQueries({ queryKey: ['apiInterfaces'] })
      queryClient.invalidateQueries({ queryKey: ['softwareRepositories', variables.projectId] })
      message.success(variables.kind === 'create' ? '接口已创建' : '接口已保存')

      const current = activeSessionRef.current
      if (!current.mounted || current.routeKey !== variables.routeKey || current.sessionId !== variables.sessionId) {
        return
      }
      if (current.editVersion === variables.editVersion) {
        current.dirty = false
        current.appliedVersion = typeof data.version === 'number' ? data.version : null
        setDraft(data)
        setTagsText(data.tags.join(', '))
        setJsonTexts(jsonTextsOf(data))
        setDirty(false)
        if (variables.kind === 'create') {
          navigate(`/asset-library/interfaces/${data.interfaceId}`, { replace: true })
        }
      }
    },
    onError: error => message.error(getErrorMessage(error)),
    onSettled: (_data, _error, variables) => {
      setPendingSaves(previous => previous.filter(item => item.id !== variables.saveId))
    },
  })

  const deleteMutation = useMutation({
    mutationFn: async (variables: DeleteInterfaceVariables) => {
      await interfaceLibraryApi.deleteApiInterface(variables.interfaceId)
    },
    onSuccess: (_result, variables) => {
      message.success('接口已删除')
      queryClient.removeQueries({ queryKey: ['apiInterface', variables.projectId, variables.interfaceId] })
      queryClient.invalidateQueries({ queryKey: ['apiInterfaces'] })
      queryClient.invalidateQueries({ queryKey: ['softwareRepositories', variables.projectId] })
      const current = activeSessionRef.current
      if (current.mounted && current.routeKey === variables.routeKey && current.sessionId === variables.sessionId) {
        navigate('/asset-library?tab=interfaces')
      }
    },
    onError: error => message.error(getErrorMessage(error)),
  })

  function submitSave() {
    try {
      if (!draft) throw new Error('接口尚未加载')
      if (!isCreate && draft.interfaceId !== interfaceId) {
        throw new Error('接口正在切换，请稍候再保存')
      }
      if (!interfaceInActiveProject) throw new Error('接口不属于当前项目')
      const payload = buildPayload(draft, tagsText, jsonTexts)
      const saveId = ++pendingSaveIdRef.current
      const base = {
        saveId,
        routeKey,
        projectId,
        sessionId: activeSessionRef.current.sessionId,
        editVersion: activeSessionRef.current.editVersion,
        payload,
      }
      if (isCreate) {
        if (!draft.softwareRepositoryId) throw new Error('请选择所属软件仓库')
        saveMutation.mutate({
          ...base,
          kind: 'create',
          softwareRepositoryId: draft.softwareRepositoryId,
        })
        return
      }
      saveMutation.mutate({
        ...base,
        kind: 'update',
        interfaceId: draft.interfaceId,
      })
    } catch (error) {
      message.error(getErrorMessage(error))
    }
  }

  return {
    isSaving: pendingSaves.some(item => item.routeKey === routeKey && item.sessionId === sessionId),
    saveMutation,
    submitSave,
    deleteMutation,
  }
}
