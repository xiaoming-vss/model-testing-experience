import {
  buildApiCaseUpdatePayload,
  buildCaseFormValues,
  equalApiCaseFormValues,
  getCaseId,
  mergeApiCaseWithFormValues,
  mergeDefinedApiCaseFields,
  serializeCaseValues,
  sortCasesByOrderNo,
  type ApiCaseFormValues
} from '@/features/api-automation/utils/apiCaseEditor'
import {
  api,
  type ApiCase
} from '@/services/api'
import type { ListResponse } from '@/shared/api/request'
import { message } from '@/shared/utils/feedback'
import {
  getErrorMessage
} from '@/utils/format'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import type { FormInstance } from 'antd'
import { DRAFT_CASE_ID } from '../config/collectionConfig'

type Options = {
  setEditingCase: React.Dispatch<React.SetStateAction<ApiCase | null>>
  setSelectedCaseId: React.Dispatch<React.SetStateAction<string>>
  caseForm: FormInstance<ApiCaseFormValues>
  collectionId: string
  caseOrderIds: string[]
  cases: ApiCase[]
  setDraftCaseValues: React.Dispatch<React.SetStateAction<ApiCaseFormValues | null>>
  caseOrderRollbackRef: React.RefObject<string[]>
  setCaseOrderIds: React.Dispatch<React.SetStateAction<string[]>>
  selectedCaseId: string
  existingDrafts: React.RefObject<Map<string, ApiCaseFormValues>>
  editingCase: ApiCase | null
  setDraggingCaseId: React.Dispatch<React.SetStateAction<string | null>>
}

export function useApiCaseEditing({ setEditingCase, setSelectedCaseId, caseForm, collectionId, caseOrderIds, cases, setDraftCaseValues, caseOrderRollbackRef, setCaseOrderIds, editingCase, setDraggingCaseId, selectedCaseId, existingDrafts }: Options) {
  const queryClient = useQueryClient()
  function syncCaseDetailState(apiCase: ApiCase) {
    const caseId = getCaseId(apiCase)
    setEditingCase(apiCase)
    setSelectedCaseId(caseId)
    caseForm.setFieldsValue(buildCaseFormValues(apiCase))
  }

  function cacheSavedCase(saved: ApiCase, created = false) {
    const id = getCaseId(saved)
    queryClient.setQueryData<ListResponse<ApiCase>>(['apiCases', collectionId], current => {
      if (!current) return current
      const items = created ? [saved, ...current] : current.map(item =>
        getCaseId(item) === id ? { ...saved, invalidatedAt: item.invalidatedAt } : item,
      )
      return Object.assign([...items], { items, total: items.length })
    })
  }

  // create/update 的响应本身就是完整用例，直接用响应 + 提交值合并，
  // 不再保存后补一次详情请求。
  function resolveCompleteCaseAfterSave(savedCase: ApiCase, submittedValues: ApiCaseFormValues, previousCase?: ApiCase | null) {
    return mergeDefinedApiCaseFields(mergeApiCaseWithFormValues(previousCase ?? savedCase, submittedValues), savedCase)
  }

  const createCaseMutation = useMutation({
    mutationFn: (values: ApiCaseFormValues) =>
      api.createApiCase(collectionId, {
        ...serializeCaseValues(values),
        orderNo: 1,
      }),
    onSuccess: async (createdCase, values) => {
      const createdCaseId = getCaseId(createdCase)
      const currentOrderIds = (caseOrderIds.length > 0 ? caseOrderIds : sortCasesByOrderNo(cases).map((item) => getCaseId(item))).filter(Boolean)
      const nextOrderIds = [createdCaseId, ...currentOrderIds.filter((id) => id !== createdCaseId)]
      const completeCase = resolveCompleteCaseAfterSave(createdCase, values)

      message.success('用例已创建')
      setDraftCaseValues(null)
      cacheSavedCase(completeCase, true)
      if (selectedCaseId === DRAFT_CASE_ID) syncCaseDetailState(completeCase)
      caseOrderRollbackRef.current = caseOrderIds
      setCaseOrderIds(nextOrderIds)
      reorderCasesMutation.mutate(nextOrderIds)

      queryClient.invalidateQueries({ queryKey: ['apiCases', collectionId] })
    },
    onError: (error) => message.error(getErrorMessage(error)),
  })

  const updateCaseMutation = useMutation({
    mutationFn: async (values: ApiCaseFormValues) => {
      if (!editingCase) throw new Error('用例详情加载中，请稍后再试')
      const payload = buildApiCaseUpdatePayload(editingCase, values)
      const saved = await api.updateApiCase(getCaseId(editingCase), payload)
      return resolveCompleteCaseAfterSave(saved, values, editingCase)
    },
    onSuccess: (completeCase, values) => {
      const caseId = getCaseId(completeCase)
      cacheSavedCase(completeCase)
      const draft = selectedCaseId === caseId ? caseForm.getFieldsValue(true) as ApiCaseFormValues : existingDrafts.current.get(caseId)
      const unchanged = !draft || equalApiCaseFormValues(values, draft)
      if (unchanged) existingDrafts.current.delete(caseId)
      if (selectedCaseId === caseId) {
        if (unchanged) syncCaseDetailState(completeCase)
        else setEditingCase(completeCase)
      }
      message.success('用例已更新')
      queryClient.invalidateQueries({ queryKey: ['apiCases', collectionId] })
    },
    onError: (error) => message.error(getErrorMessage(error)),
  })

  const deleteCaseMutation = useMutation({
    mutationFn: (caseId: string) => api.deleteApiCase(caseId),
    onSuccess: (_, caseId) => {
      message.success('用例已删除')
      setCaseOrderIds((current) => current.filter((id) => id !== caseId))
      setSelectedCaseId((current) => (current === caseId ? '' : current))
      existingDrafts.current.delete(caseId)
      if (selectedCaseId === caseId) setEditingCase(null)
      queryClient.invalidateQueries({ queryKey: ['apiCases', collectionId] })
    },
  })

  const reorderCasesMutation = useMutation({
    // 一次拖拽只提交一条批量排序请求；响应即完整的新顺序，直接写入缓存，不再整表重拉。
    mutationFn: (nextOrderIds: string[]) => api.reorderApiCases(collectionId, nextOrderIds),
    onSuccess: (result) => {
      message.success('用例顺序已更新')
      queryClient.setQueryData(['apiCases', collectionId], result)
    },
    onError: (error) => {
      setCaseOrderIds(caseOrderRollbackRef.current)
      message.error(getErrorMessage(error))
    },
    onSettled: () => {
      caseOrderRollbackRef.current = []
      setDraggingCaseId(null)
    },
  })
  return { createCaseMutation, updateCaseMutation, deleteCaseMutation, reorderCasesMutation }
}
