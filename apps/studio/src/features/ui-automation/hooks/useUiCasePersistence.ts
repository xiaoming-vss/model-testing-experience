import { useMutation } from '@tanstack/react-query'
import { Modal } from 'antd'

import { api, type UiTestCase } from '@/services/api'
import { type ListResponse } from '@/shared/api/request'
import { message } from '@/shared/utils/feedback'
import { getErrorMessage, normalizeUiTestCaseId } from '@/utils/format'
import { buildUiTestCaseUpdatePayload } from '@/utils/updatePayload'
import {
  DRAFT_CASE_ID,
  createDefaultUiTestCaseFormValues,
  serializeSteps,
  serializeUiTestCaseValues,
  sortUiTestCases,
  type UiTestCaseFormValues,
} from '../utils/uiTestCaseEditor'
import type { UiCaseSuite } from './useUiCaseSuite'
import type { UiCaseOrder } from './useUiCaseOrder'
import type { UiCaseDraft } from './useUiCaseDraft'

export function useUiCasePersistence(
  suite: UiCaseSuite,
  order: UiCaseOrder,
  draft: UiCaseDraft,
) {
  const { suiteId, queryClient, uiTestCases } = suite
  const { caseOrderIds, setCaseOrderIds, caseOrderRollbackRef, reorderCasesMutation } = order
  const { selection, setSelectedCaseId, setCaseDirty, setDraftCaseValues, setEditingCase,
    existingDrafts, caseForm, getCompleteCaseFormValues, syncCaseDetailState } = draft
  function cacheSavedCase(saved: UiTestCase, created = false) {
    const caseId = normalizeUiTestCaseId(saved)
    queryClient.setQueryData<ListResponse<UiTestCase>>(['uiTestCases', suiteId], current => {
      if (!current) return current
      const items = created ? [...current, saved] : current.map(item =>
        normalizeUiTestCaseId(item) === caseId ? { ...saved, invalidatedAt: item.invalidatedAt } : item,
      )
      return Object.assign([...items], { items, total: items.length })
    })
  }

  const createCaseMutation = useMutation({
    mutationFn: (values: UiTestCaseFormValues) =>
      api.createUiTestCase(suiteId, (() => {
        const currentOrderIds = (caseOrderIds.length > 0 ? caseOrderIds : sortUiTestCases(uiTestCases).map((item) => normalizeUiTestCaseId(item))).filter(Boolean)
        return {
          ...serializeUiTestCaseValues(values),
          orderNo: currentOrderIds.length + 1,
        }
      })()),
    onSuccess: (createdCase) => {
      const createdCaseId = normalizeUiTestCaseId(createdCase)
      const currentOrderIds = (caseOrderIds.length > 0 ? caseOrderIds : sortUiTestCases(uiTestCases).map((item) => normalizeUiTestCaseId(item))).filter(Boolean)
      const nextOrderIds = [...currentOrderIds.filter((id) => id !== createdCaseId), createdCaseId]
      message.success('UI测试用例已创建')
      setDraftCaseValues(null)
      cacheSavedCase(createdCase, true)
      if (selection.current === DRAFT_CASE_ID) syncCaseDetailState(createdCase)
      caseOrderRollbackRef.current = caseOrderIds
      setCaseOrderIds(nextOrderIds)
      reorderCasesMutation.mutate(nextOrderIds)
      queryClient.invalidateQueries({ queryKey: ['uiTestCases', suiteId] })
    },
    onError: (error) => message.error(getErrorMessage(error)),
  })

  const updateCaseMutation = useMutation({
    mutationFn: ({ values, editingCase }: { values: UiTestCaseFormValues; editingCase: UiTestCase }) => {
      const payload = buildUiTestCaseUpdatePayload(editingCase, {
        name: values.name,
        enabled: values.enabled,
        orderNo: editingCase.orderNo,
        stepsJson: serializeSteps(values.steps),
      })
      return api.updateUiTestCase(normalizeUiTestCaseId(editingCase), payload)
    },
    onSuccess: (updatedCase, { values }) => {
      const caseId = normalizeUiTestCaseId(updatedCase)
      cacheSavedCase(updatedCase)
      const draft = selection.current === caseId ? getCompleteCaseFormValues() : existingDrafts.current.get(caseId)
      const unchanged = !draft || JSON.stringify(serializeUiTestCaseValues(draft)) === JSON.stringify(serializeUiTestCaseValues(values))
      if (unchanged) existingDrafts.current.delete(caseId)
      if (selection.current === caseId) {
        if (unchanged) syncCaseDetailState(updatedCase)
        else setEditingCase(updatedCase)
      }
      message.success('UI测试用例已更新')
      queryClient.invalidateQueries({ queryKey: ['uiTestCases', suiteId] })
    },
    onError: (error) => message.error(getErrorMessage(error)),
  })

  const deleteCaseMutation = useMutation({
    mutationFn: (caseId: string) => api.deleteUiTestCase(caseId),
    onSuccess: (_, caseId) => {
      message.success('UI测试用例已删除')
      setCaseOrderIds((current) => current.filter((id) => id !== caseId))
      if (selection.current === caseId) {
        setSelectedCaseId('')
        setEditingCase(null)
        setCaseDirty(false)
        caseForm.setFieldsValue(createDefaultUiTestCaseFormValues())
      }
      existingDrafts.current.delete(caseId)
      queryClient.invalidateQueries({ queryKey: ['uiTestCases', suiteId] })
    },
    onError: (error) => {
      message.error(getErrorMessage(error))
    },
  })

  function confirmDeleteCase(caseId: string, caseName: string) {
    if (!caseId) return
    Modal.confirm({
      title: '删除 UI 测试用例',
      content: `确认删除“${caseName || '未命名用例'}”？删除后不可恢复。`,
      okText: '删除',
      okButtonProps: { danger: true },
      cancelText: '取消',
      onOk: () => {
        deleteCaseMutation.mutate(caseId)
      },
    })
  }

  return {
    createCaseMutation, updateCaseMutation, deleteCaseMutation, confirmDeleteCase,
  }
}

export type UiCasePersistence = ReturnType<typeof useUiCasePersistence>
