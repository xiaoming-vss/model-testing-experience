import { Form } from 'antd'
import { useLayoutEffect, useMemo, useRef, useState } from 'react'

import { type UiTestCase } from '@/services/api'
import { normalizeUiTestCaseId } from '@/utils/format'
import { type UiTemplateFieldKey } from '../utils/detailView'
import { formatUiCaseSerial } from '../utils/detailRunView'
import {
  DRAFT_CASE_ID,
  buildUiTestCaseFormValues,
  createDefaultUiTestCaseFormValues,
  serializeSteps,
  type UiTestCaseFormValues,
} from '../utils/uiTestCaseEditor'
import type { UiCaseSuite } from './useUiCaseSuite'
import type { UiCaseOrder } from './useUiCaseOrder'

export function useUiCaseDraft(
  suite: UiCaseSuite,
  order: UiCaseOrder,
) {
  const { uiTestCases, casesQuery } = suite
  const { visibleCases, orderedCases } = order
  const [selectedCaseId, setSelectedCaseId] = useState('')
  const [caseDirty, setCaseDirty] = useState(false)
  const [flowLevel, setFlowLevel] = useState<'cases' | 'steps'>('cases')
  const [selectedStepIndex, setSelectedStepIndex] = useState(0)
  const [draftCaseValues, setDraftCaseValues] = useState<UiTestCaseFormValues | null>(null)
  const [editingCase, setEditingCase] = useState<UiTestCase | null>(null)
  const existingDrafts = useRef(new Map<string, UiTestCaseFormValues>())
  const [templatePickerTarget, setTemplatePickerTarget] = useState<{ stepIndex: number; fieldKey: UiTemplateFieldKey } | null>(null)
  const [caseForm] = Form.useForm<UiTestCaseFormValues>()
  const activeCaseId = selectedCaseId && selectedCaseId !== DRAFT_CASE_ID ? selectedCaseId : ''
  const selectedCase = uiTestCases.find(item => normalizeUiTestCaseId(item) === activeCaseId)
  const isCreatingCase = selectedCaseId === DRAFT_CASE_ID
  const watchedSteps = Form.useWatch('steps', { form: caseForm, preserve: true }) ?? []
  const watchedEnabled = Form.useWatch('enabled', { form: caseForm, preserve: true }) ?? false

  function getCompleteCaseFormValues() {
    const allValues = caseForm.getFieldsValue(true) as Partial<UiTestCaseFormValues>
    return {
      ...createDefaultUiTestCaseFormValues(),
      ...allValues,
      steps: allValues.steps ?? [],
    } satisfies UiTestCaseFormValues
  }

  function syncCaseDetailState(nextCase: UiTestCase) {
    const caseId = normalizeUiTestCaseId(nextCase)
    if (!caseId) return

    setEditingCase(nextCase)
    setSelectedCaseId(caseId)
    setCaseDirty(false)
    caseForm.setFieldsValue(buildUiTestCaseFormValues(nextCase))
    existingDrafts.current.delete(caseId)
  }

  const draftCase = useMemo<UiTestCase | null>(
    () =>
      draftCaseValues
        ? {
          caseId: DRAFT_CASE_ID,
          name: draftCaseValues.name?.trim() || '未保存用例',
          enabled: draftCaseValues.enabled,
          stepsJson: serializeSteps(draftCaseValues.steps),
        }
        : null,
    [draftCaseValues],
  )

  const caseList = useMemo(() => (draftCase ? [...visibleCases, draftCase] : visibleCases), [draftCase, visibleCases])
  const caseSerial = formatUiCaseSerial(editingCase?.orderNo ?? (isCreatingCase ? undefined : orderedCases.findIndex((item) => normalizeUiTestCaseId(item) === activeCaseId) + 1))
  useLayoutEffect(() => {
    setSelectedStepIndex(0)
    setTemplatePickerTarget(null)
  }, [selectedCaseId])

  useLayoutEffect(() => {
    const previousId = editingCase ? normalizeUiTestCaseId(editingCase) : ''
    if (activeCaseId && previousId === activeCaseId) return
    if (previousId && selectedCaseId !== previousId) {
      if (caseDirty) existingDrafts.current.set(previousId, caseForm.getFieldsValue(true) as UiTestCaseFormValues)
      else existingDrafts.current.delete(previousId)
    }

    if (isCreatingCase) {
      setEditingCase(null)
      setCaseDirty(true)
      caseForm.setFieldsValue(draftCaseValues ?? createDefaultUiTestCaseFormValues())
    } else if (selectedCase) {
      const draft = existingDrafts.current.get(activeCaseId)
      setEditingCase(selectedCase)
      setCaseDirty(Boolean(draft))
      caseForm.setFieldsValue(draft ?? buildUiTestCaseFormValues(selectedCase))
    } else if (editingCase && !selectedCaseId) {
      setEditingCase(null)
      setCaseDirty(false)
      caseForm.setFieldsValue(createDefaultUiTestCaseFormValues())
    }
  }, [activeCaseId, caseDirty, caseForm, draftCaseValues, editingCase, isCreatingCase, selectedCase, selectedCaseId])

  // 用例列表到达后立刻补上默认选中，避免首帧落到“未找到”兜底。
  useLayoutEffect(() => {
    if (caseList.length === 0) {
      if (selectedCaseId) {
        setSelectedCaseId('')
      }
      return
    }

    const exists = caseList.some((item) => normalizeUiTestCaseId(item) === selectedCaseId)
    if (!selectedCaseId || !exists) {
      setSelectedCaseId(normalizeUiTestCaseId(caseList[0]))
    }
  }, [caseList, selectedCaseId])

  function openCreateCase() {
    setFlowLevel('steps')
    const nextDraft = draftCaseValues ?? createDefaultUiTestCaseFormValues()
    setDraftCaseValues(nextDraft)
    setSelectedCaseId(DRAFT_CASE_ID)
    setSelectedStepIndex(0)
  }

  function handleDiscardDraft() {
    setDraftCaseValues(null)
    setCaseDirty(false)
    const fallbackCase = orderedCases[0] ?? null
    if (fallbackCase) {
      setSelectedCaseId(normalizeUiTestCaseId(fallbackCase))
      return
    }

    setSelectedCaseId('')
    setEditingCase(null)
    caseForm.setFieldsValue(createDefaultUiTestCaseFormValues())
  }

  function handleSelectCase(caseId: string) {
    setFlowLevel('steps')
    setTemplatePickerTarget(null)
    if (caseId !== selectedCaseId) {
      setSelectedStepIndex(0)
    }
    setSelectedCaseId(caseId)
  }

  const showEditorForm = isCreatingCase || (Boolean(activeCaseId) && Boolean(editingCase) && normalizeUiTestCaseId(editingCase!) === activeCaseId)
  const caseDetailLoading = !showEditorForm && (!activeCaseId || casesQuery.isPending || Boolean(selectedCase))
  const hasUnsavedCaseChanges = caseDirty

  const selection = useRef(selectedCaseId)
  useLayoutEffect(() => {
    selection.current = selectedCaseId
  }, [selectedCaseId])

  return {
    selectedCaseId, setSelectedCaseId, caseDirty, setCaseDirty, flowLevel, setFlowLevel,
    selectedStepIndex, setSelectedStepIndex, draftCaseValues, setDraftCaseValues,
    editingCase, setEditingCase, existingDrafts, selection, templatePickerTarget, setTemplatePickerTarget,
    caseForm, activeCaseId, selectedCase, isCreatingCase, watchedSteps, watchedEnabled,
    getCompleteCaseFormValues, syncCaseDetailState, draftCase, caseList, caseSerial, openCreateCase,
    handleDiscardDraft, handleSelectCase, showEditorForm, caseDetailLoading, hasUnsavedCaseChanges,
  }
}

export type UiCaseDraft = ReturnType<typeof useUiCaseDraft>
