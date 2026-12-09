import type { FormInstance } from 'antd'
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type Dispatch, type DragEvent, type SetStateAction } from 'react'
import type { ApiCase } from '@/services/api'
import type { ProjectAction } from '@/domain/projects/types'
import type { CaseInvalidationFilter } from '@/shared/utils/caseInvalidation'
import { isCaseInvalidated } from '@/shared/utils/caseInvalidation'
import { DRAFT_CASE_ID } from '../config/collectionConfig'
import {
  buildCaseFormValues,
  createDefaultCaseFormValues,
  equalApiCaseFormValues,
  getCaseId,
  moveArrayItem,
  sortCasesByOrderNo,
  type ApiCaseFormValues,
} from '../utils/apiCaseEditor'
import { useApiCaseEditing } from './useApiCaseEditing'

export function useApiCaseState({
  collectionId,
  cases,
  caseForm,
  can,
  activeCaseId,
  selectedCaseId,
  setSelectedCaseId,
  invalidatedFilter,
}: {
  collectionId: string
  cases: ApiCase[]
  invalidatedFilter: CaseInvalidationFilter
  caseForm: FormInstance<ApiCaseFormValues>
  can: (action: ProjectAction) => boolean
  activeCaseId: string
  selectedCaseId: string
  setSelectedCaseId: Dispatch<SetStateAction<string>>
}) {
  const [editingCase, setEditingCase] = useState<ApiCase | null>(null)
  const [draftCaseValues, setDraftCaseValues] = useState<ApiCaseFormValues | null>(null)
  const existingDrafts = useRef(new Map<string, ApiCaseFormValues>())
  const [caseSearch, setCaseSearch] = useState('')
  const [caseOrderIds, setCaseOrderIds] = useState<string[]>([])
  const [draggingCaseId, setDraggingCaseId] = useState<string | null>(null)

  const caseOrderRollbackRef = useRef<string[]>([])
  const isCreatingCase = selectedCaseId === DRAFT_CASE_ID
  const selectedCase = cases.find((item) => getCaseId(item) === activeCaseId)

  function getCompleteCaseFormValues() {
    const allValues = caseForm.getFieldsValue(true) as Partial<ApiCaseFormValues>

    return {
      ...createDefaultCaseFormValues(),
      ...allValues,
      headers: allValues.headers ?? [],
      query: allValues.query ?? [],
    } satisfies ApiCaseFormValues
  }

  const { createCaseMutation, updateCaseMutation, deleteCaseMutation, reorderCasesMutation } = useApiCaseEditing({
    setEditingCase, setSelectedCaseId, caseForm, collectionId, caseOrderIds, cases,
    setDraftCaseValues, caseOrderRollbackRef, setCaseOrderIds, setDraggingCaseId,
    selectedCaseId, existingDrafts,
  })
  const savingCaseId = updateCaseMutation.isPending ? getCaseId(updateCaseMutation.variables.caseRecord) : ''

  useLayoutEffect(() => {
    existingDrafts.current.clear()
    setEditingCase(null)
    setDraftCaseValues(null)
    setSelectedCaseId('')
  }, [collectionId, setSelectedCaseId])

  useLayoutEffect(() => {
    const previousId = editingCase ? getCaseId(editingCase) : ''
    if (activeCaseId && previousId === activeCaseId) return
    if (editingCase && selectedCaseId !== previousId) {
      const values = caseForm.getFieldsValue(true) as ApiCaseFormValues
      if (previousId === savingCaseId || !equalApiCaseFormValues(buildCaseFormValues(editingCase), values)) {
        existingDrafts.current.set(previousId, values)
      } else {
        existingDrafts.current.delete(previousId)
      }
    }

    if (isCreatingCase) {
      setEditingCase(null)
      caseForm.setFieldsValue(draftCaseValues ?? createDefaultCaseFormValues())
    } else if (selectedCase) {
      setEditingCase(selectedCase)
      caseForm.setFieldsValue(existingDrafts.current.get(activeCaseId) ?? buildCaseFormValues(selectedCase))
    } else if (editingCase && !selectedCaseId) {
      setEditingCase(null)
      caseForm.setFieldsValue(createDefaultCaseFormValues())
    }
  }, [activeCaseId, caseForm, draftCaseValues, editingCase, isCreatingCase, savingCaseId, selectedCase, selectedCaseId])

  const openCreateDrawer = useCallback(() => {
    const nextDraft = draftCaseValues ?? createDefaultCaseFormValues()
    setDraftCaseValues(nextDraft)
    setSelectedCaseId(DRAFT_CASE_ID)
  }, [draftCaseValues, setSelectedCaseId])

  const filteredCases = useMemo(() => {
    const keyword = caseSearch.trim().toLowerCase()
    const statusFiltered = cases.filter((item) => {
      if (invalidatedFilter === 'valid') return !isCaseInvalidated(item)
      if (invalidatedFilter === 'invalid') return isCaseInvalidated(item)
      return true
    })
    if (!keyword) return statusFiltered

    return statusFiltered.filter((item) =>
      [item.name, item.urlTemplate, item.description, item.method]
        .filter(Boolean)
        .some((field) => String(field).toLowerCase().includes(keyword)),
    )
  }, [caseSearch, cases, invalidatedFilter])

  const orderedByRuleCases = useMemo(() => sortCasesByOrderNo(filteredCases), [filteredCases])

  const draftCase = useMemo<ApiCase | null>(
    () =>
      draftCaseValues
        ? {
          caseId: DRAFT_CASE_ID,
          name: draftCaseValues.name?.trim() || '未保存用例',
          description: draftCaseValues.description,
          method: draftCaseValues.method || 'POST',
          urlTemplate: draftCaseValues.path?.trim() || '/v1/example',
          enabled: draftCaseValues.enabled,
        }
        : null,
    [draftCaseValues],
  )

  useEffect(() => {
    if (reorderCasesMutation.isPending) return

    const nextIds = sortCasesByOrderNo(cases)
      .map((item) => getCaseId(item))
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
  }, [cases, reorderCasesMutation.isPending])

  const orderedCases = useMemo(() => {
    if (caseOrderIds.length === 0) return orderedByRuleCases

    const caseMap = new Map(orderedByRuleCases.map((item) => [getCaseId(item), item]))
    const ordered = caseOrderIds.map((caseId) => caseMap.get(caseId)).filter(Boolean) as ApiCase[]
    const missing = orderedByRuleCases.filter((item) => !caseOrderIds.includes(getCaseId(item)))
    return [...ordered, ...missing]
  }, [caseOrderIds, orderedByRuleCases])

  const sidebarCases = useMemo(() => (draftCase ? [draftCase, ...orderedCases] : orderedCases), [draftCase, orderedCases])
  const canReorder =
    can('write') && caseSearch.trim().length === 0 && invalidatedFilter === 'all'

  useEffect(() => {
    if (sidebarCases.length === 0) {
      if (selectedCaseId) {
        setSelectedCaseId('')
      }
      return
    }

    const exists = sidebarCases.some((item) => getCaseId(item) === selectedCaseId)
    if (!selectedCaseId || !exists) {
      const fallbackCase = sidebarCases[0]
      const fallbackId = getCaseId(fallbackCase)
      setSelectedCaseId(fallbackId)
    }
  }, [selectedCaseId, setSelectedCaseId, sidebarCases])

  const handleDiscardDraft = useCallback(() => {
    setDraftCaseValues(null)
    const fallbackCase = filteredCases[0] ?? null
    if (fallbackCase) {
      setSelectedCaseId(getCaseId(fallbackCase))
      return
    }
    setSelectedCaseId('')
    setEditingCase(null)
    caseForm.setFieldsValue(createDefaultCaseFormValues())
  }, [caseForm, filteredCases, setSelectedCaseId])

  const handleCaseDragStart = useCallback((event: DragEvent<HTMLDivElement>, caseId: string) => {
    if (!canReorder || caseId === DRAFT_CASE_ID) return
    setDraggingCaseId(caseId)
    event.dataTransfer.effectAllowed = 'move'
    event.dataTransfer.setData('text/plain', caseId)
  }, [canReorder])

  const reorderCases = reorderCasesMutation.mutate
  const deleteCase = deleteCaseMutation.mutate
  const handleCaseDrop = useCallback((targetCaseId: string) => {
    if (!draggingCaseId || draggingCaseId === targetCaseId || !canReorder) return
    if (draggingCaseId === DRAFT_CASE_ID || targetCaseId === DRAFT_CASE_ID) return

    const baseOrderIds = (caseOrderIds.length > 0 ? caseOrderIds : orderedCases.map((item) => getCaseId(item)).filter(Boolean)).filter(
      (caseId) => caseId !== DRAFT_CASE_ID,
    )
    const fromIndex = baseOrderIds.indexOf(draggingCaseId)
    const toIndex = baseOrderIds.indexOf(targetCaseId)
    if (fromIndex < 0 || toIndex < 0 || fromIndex === toIndex) return

    const nextOrderIds = moveArrayItem(baseOrderIds, fromIndex, toIndex)
    caseOrderRollbackRef.current = caseOrderIds
    setCaseOrderIds(nextOrderIds)
    reorderCases(nextOrderIds)
  }, [canReorder, caseOrderIds, draggingCaseId, orderedCases, reorderCases])

  const handleDeleteCase = useCallback((caseId: string) => deleteCase(caseId), [deleteCase])
  const handleCaseDragEnd = useCallback(() => setDraggingCaseId(null), [])

  return {
    editingCase,
    draftCaseValues,
    setDraftCaseValues,
    selectedCaseId,
    setSelectedCaseId,
    caseSearch,
    setCaseSearch,
    caseOrderIds,
    setCaseOrderIds,
    draggingCaseId,
    caseOrderRollbackRef,
    isCreatingCase,
    getCompleteCaseFormValues,
    createCaseMutation,
    updateCaseMutation,
    deleteCaseMutation,
    reorderCasesMutation,
    filteredCases,
    orderedCases,
    sidebarCases,
    selectedCase,
    canReorder,
    openCreateDrawer,
    handleDiscardDraft,
    handleCaseDragStart,
    handleCaseDrop,
    handleCaseDragEnd,
    handleDeleteCase,
  } as const
}
