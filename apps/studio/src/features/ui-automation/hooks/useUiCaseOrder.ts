import { useMutation } from '@tanstack/react-query'
import { useEffect, useMemo, useRef, useState } from 'react'

import { api, type UiTestCase } from '@/services/api'
import { useYamlCaseImport } from '@/shared/hooks/useYamlCaseImport'
import { applyConfirmedCaseInvalidation, isCaseInvalidated, type CaseInvalidationFilter } from '@/shared/utils/caseInvalidation'
import { message } from '@/shared/utils/feedback'
import { getErrorMessage, normalizeUiTestCaseId } from '@/utils/format'
import { DRAFT_CASE_ID, sortUiTestCases } from '../utils/uiTestCaseEditor'
import type { UiCaseSuite } from './useUiCaseSuite'

export function useUiCaseOrder(
  suite: UiCaseSuite,
) {
  const { suiteId, queryClient, can, projectId, uiTestCases } = suite
  const [invalidatedFilter, setInvalidatedFilter] = useState<CaseInvalidationFilter>('all')
  const [caseStatusOpen, setCaseStatusOpen] = useState(false)
  const [caseOrderIds, setCaseOrderIds] = useState<string[]>([])
  const caseOrderRollbackRef = useRef<string[]>([])
  const reorderCasesMutation = useMutation({
    mutationFn: async (nextOrderIds: string[]) => {
      const caseMap = new Map(uiTestCases.map((item) => [normalizeUiTestCaseId(item), item]))

      await Promise.all(
        nextOrderIds.map((caseId, index) => {
          const targetCase = caseMap.get(caseId)
          const nextOrderNo = index + 1

          if (targetCase?.orderNo === nextOrderNo) return Promise.resolve()
          return api.updateUiTestCase(caseId, { orderNo: nextOrderNo })
        }),
      )
    },
    onSuccess: () => {
      message.success('用例顺序已更新')
      queryClient.invalidateQueries({ queryKey: ['uiTestCases', suiteId] })
    },
    onError: (error) => {
      setCaseOrderIds(caseOrderRollbackRef.current)
      queryClient.invalidateQueries({ queryKey: ['uiTestCases', suiteId] })
      message.error(getErrorMessage(error))
    },
    onSettled: () => {
      caseOrderRollbackRef.current = []
    },
  })

  const {
    submitCaseImport: handleImportUiCases,
    ...caseImport
  } = useYamlCaseImport({
    targetId: suiteId,
    generatedFileName: `ui-suite-${suiteId || 'cases'}.yaml`,
    onUpload: ({ targetId, file, filename }) => api.importUiTestCases(targetId, file, filename),
    onSuccess: (result, { targetId }) => {
      const importedCaseCount = result.importedCaseCount ?? 0
      message.success(`导入成功：${importedCaseCount} 条用例，${result.importedStepCount ?? 0} 个步骤`)
      queryClient.invalidateQueries({ queryKey: ['uiTestCases', targetId] })
    },
  })

  const orderedCases = useMemo(() => {
    const byRule = sortUiTestCases(uiTestCases)
    if (caseOrderIds.length === 0) return byRule

    const caseMap = new Map(byRule.map((item) => [normalizeUiTestCaseId(item), item]))
    const ordered = caseOrderIds.map((caseId) => caseMap.get(caseId)).filter(Boolean) as UiTestCase[]
    const missing = byRule.filter((item) => !caseOrderIds.includes(normalizeUiTestCaseId(item)))
    return [...ordered, ...missing]
  }, [caseOrderIds, uiTestCases])

  const visibleCases = useMemo(
    () =>
      orderedCases.filter((item) => {
        if (invalidatedFilter === 'valid') return !isCaseInvalidated(item)
        if (invalidatedFilter === 'invalid') return isCaseInvalidated(item)
        return true
      }),
    [invalidatedFilter, orderedCases],
  )
  const canReorder = can('write') && invalidatedFilter === 'all'
  const hasRunnableCases = uiTestCases.some((item) => !isCaseInvalidated(item))
  const invalidatedCaseCount = uiTestCases.filter((item) => isCaseInvalidated(item)).length
  useEffect(() => {
    if (reorderCasesMutation.isPending) return

    const nextIds = sortUiTestCases(uiTestCases)
      .map((item) => normalizeUiTestCaseId(item))
      .filter(Boolean)

    setCaseOrderIds((current) => {
      if (nextIds.length === 0) return current.length === 0 ? current : []
      if (current.length === 0) return nextIds

      const currentFiltered = current.filter((id) => nextIds.includes(id))
      if (currentFiltered.length === nextIds.length && currentFiltered.every((id, index) => id === nextIds[index])) {
        return currentFiltered
      }

      return nextIds
    })
  }, [reorderCasesMutation.isPending, uiTestCases])

  function applyCaseFlowOrder(order: string[]) {
    if (!canReorder || reorderCasesMutation.isPending) return
    // 草稿卡片只存在于前端，排序接口只接收已保存的用例。
    const savedOrder = order.filter((caseId) => caseId !== DRAFT_CASE_ID)
    caseOrderRollbackRef.current = caseOrderIds
    setCaseOrderIds(savedOrder)
    if (savedOrder.length > 0) reorderCasesMutation.mutate(savedOrder)
  }
  const batchInvalidateCasesMutation = useMutation({
    mutationFn: ({ caseIds, invalidated }: { caseIds: string[]; invalidated: boolean }) =>
      api.batchInvalidateUiCases(projectId, caseIds, invalidated),
    onSuccess: (result, { invalidated }) => {
      message.success(
        invalidated
          ? `已标记失效 ${result?.updatedCount ?? 0} 条用例`
          : `已恢复有效 ${result?.updatedCount ?? 0} 条用例`,
      )
      applyConfirmedCaseInvalidation<UiTestCase>(queryClient, ['uiTestCases', suiteId], result.caseIds, invalidated, normalizeUiTestCaseId)
      setCaseStatusOpen(false)
    },
    onError: (error) => message.error(getErrorMessage(error)),
  })

  return {
    caseOrderIds, setCaseOrderIds, caseOrderRollbackRef, reorderCasesMutation,
    orderedCases, visibleCases, canReorder, invalidatedFilter, setInvalidatedFilter,
    caseStatusOpen, setCaseStatusOpen, batchInvalidateCasesMutation, hasRunnableCases,
    invalidatedCaseCount, applyCaseFlowOrder, handleImportUiCases, ...caseImport,
  }
}

export type UiCaseOrder = ReturnType<typeof useUiCaseOrder>
