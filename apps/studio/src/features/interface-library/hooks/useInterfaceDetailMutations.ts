import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useRef, useState, type Dispatch, type MutableRefObject, type SetStateAction } from 'react'
import type { NavigateFunction } from 'react-router-dom'
import { message } from '@/shared/utils/feedback'
import { getErrorMessage } from '@/utils/format'
import { interfaceLibraryApi } from '../api/interfaceLibrary.api'
import type { ApiInterface } from '../types'
import { buildPayload, jsonTextsOf, type JsonTexts } from '../utils/interfaceDetailForm'

export type InterfaceEditSession = {
  routeKey: string
  sessionId: number
  editVersion: number
  dirty: boolean
}

export function useInterfaceDetailMutations({
  routeKey,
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
  const [pendingSaves, setPendingSaves] = useState<Array<{ id: number; routeKey: string }>>([])
  const pendingSaveIdRef = useRef(0)

  const saveMutation = useMutation({
    mutationFn: async () => {
      if (!draft) throw new Error('接口尚未加载')
      if (!isCreate && draft.interfaceId !== interfaceId) {
        throw new Error('接口正在切换，请稍候再保存')
      }
      if (!interfaceInActiveProject) throw new Error('接口不属于当前项目')
      const payload = buildPayload(draft, tagsText, jsonTexts)
      const submitted = {
        routeKey,
        projectId,
        isCreate,
        sessionId: activeSessionRef.current.sessionId,
        editVersion: activeSessionRef.current.editVersion,
      }
      const saveId = ++pendingSaveIdRef.current
      setPendingSaves(previous => [...previous, { id: saveId, routeKey: submitted.routeKey }])
      try {
        if (submitted.isCreate) {
          if (!draft.softwareRepositoryId) throw new Error('请选择所属软件仓库')
          const data = await interfaceLibraryApi.createApiInterface(draft.softwareRepositoryId, payload)
          return { data, submitted }
        }
        const data = await interfaceLibraryApi.updateApiInterface(draft.interfaceId, payload)
        return { data, submitted }
      } finally {
        setPendingSaves(previous => previous.filter(item => item.id !== saveId))
      }
    },
    onSuccess: ({ data, submitted }) => {
      queryClient.setQueryData(['apiInterface', submitted.projectId, data.interfaceId], data)
      queryClient.invalidateQueries({ queryKey: ['apiInterfaces'] })
      queryClient.invalidateQueries({ queryKey: ['softwareRepositories', submitted.projectId] })
      message.success(submitted.isCreate ? '接口已创建' : '接口已保存')

      const current = activeSessionRef.current
      if (current.routeKey !== submitted.routeKey || current.sessionId !== submitted.sessionId) {
        return
      }
      if (current.editVersion === submitted.editVersion) {
        current.dirty = false
        setDraft(data)
        setTagsText(data.tags.join(', '))
        setJsonTexts(jsonTextsOf(data))
        setDirty(false)
      }
      if (submitted.isCreate) {
        navigate(`/asset-library/interfaces/${data.interfaceId}`, { replace: true })
      }
    },
    onError: error => message.error(getErrorMessage(error)),
  })

  const deleteMutation = useMutation({
    mutationFn: async () => {
      const submitted = {
        interfaceId: draft!.interfaceId,
        projectId,
        routeKey,
        sessionId: activeSessionRef.current.sessionId,
      }
      await interfaceLibraryApi.deleteApiInterface(submitted.interfaceId)
      return submitted
    },
    onSuccess: submitted => {
      message.success('接口已删除')
      queryClient.removeQueries({ queryKey: ['apiInterface', submitted.projectId, submitted.interfaceId] })
      queryClient.invalidateQueries({ queryKey: ['apiInterfaces'] })
      queryClient.invalidateQueries({ queryKey: ['softwareRepositories', submitted.projectId] })
      const current = activeSessionRef.current
      if (current.routeKey === submitted.routeKey && current.sessionId === submitted.sessionId) {
        navigate('/asset-library?tab=interfaces')
      }
    },
    onError: error => message.error(getErrorMessage(error)),
  })

  return {
    isSaving: pendingSaves.some(item => item.routeKey === routeKey),
    saveMutation,
    deleteMutation,
  }
}
