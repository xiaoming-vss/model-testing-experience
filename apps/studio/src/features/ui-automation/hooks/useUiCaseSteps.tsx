import { CodeOutlined } from '@ant-design/icons'
import { Button, type InputRef } from 'antd'
import { useRef, useState } from 'react'

import { type UiTemplateFieldKey } from '../utils/detailView'
import { type UiTestStepFormValue } from '../utils/uiTestCaseEditor'
import type { UiCaseDraft } from './useUiCaseDraft'

export type UiStepTab = 'basic' | 'extract'

function shiftExpandedAfterInsert(prev: Set<number>, insertIndex: number): Set<number> {
  const next = new Set<number>()
  prev.forEach((idx) => next.add(idx >= insertIndex ? idx + 1 : idx))
  next.add(insertIndex)
  return next
}

function shiftExpandedAfterRemove(prev: Set<number>, removedIndex: number): Set<number> {
  const next = new Set<number>()
  prev.forEach((idx) => {
    if (idx < removedIndex) next.add(idx)
    else if (idx > removedIndex) next.add(idx - 1)
  })
  return next
}

function shiftExpandedAfterReorder(prev: Set<number>, from: number, to: number): Set<number> {
  if (from === to) return prev
  const next = new Set<number>()
  prev.forEach((idx) => {
    if (idx === from) next.add(to)
    else if (from < to && idx > from && idx <= to) next.add(idx - 1)
    else if (from > to && idx >= to && idx < from) next.add(idx + 1)
    else next.add(idx)
  })
  return next
}

function useUiStepTemplates(draft: UiCaseDraft) {
  const { caseForm, setCaseDirty, templatePickerTarget, setTemplatePickerTarget, watchedSteps } = draft
  const templateInputRefs = useRef<Record<string, InputRef | null>>({})

  function bindTemplateInputRef(stepIndex: number, fieldKey: UiTemplateFieldKey) {
    return (instance: InputRef | null) => {
      templateInputRefs.current[`${stepIndex}:${fieldKey}`] = instance
    }
  }

  const templatePickerStep = templatePickerTarget ? watchedSteps[templatePickerTarget.stepIndex] : undefined
  const templatePickerUsesXpath =
    templatePickerTarget?.fieldKey === 'locatorValue' && templatePickerStep?.locatorType === 'xpath'

  function formatEnvironmentTokenForTarget(name: string) {
    if (name === 'baseUrl') return '{{baseUrl}}'
    return templatePickerUsesXpath ? `{{${name}|xpath}}` : `{{${name}}}`
  }

  function insertTemplateToken(stepIndex: number, fieldKey: UiTemplateFieldKey, token: string) {
    setCaseDirty(true)
    const path: ['steps', number, UiTemplateFieldKey] = ['steps', stepIndex, fieldKey]
    const currentValue = (caseForm.getFieldValue(path) as string | undefined) ?? ''
    const inputElement = templateInputRefs.current[`${stepIndex}:${fieldKey}`]?.input ?? null
    if (!inputElement) {
      caseForm.setFieldValue(path, `${currentValue}${token}`)
      setTemplatePickerTarget(null)
      return
    }
    const start = inputElement.selectionStart ?? currentValue.length
    const end = inputElement.selectionEnd ?? currentValue.length
    const nextCursor = start + token.length
    caseForm.setFieldValue(path, `${currentValue.slice(0, start)}${token}${currentValue.slice(end)}`)
    setTemplatePickerTarget(null)
    requestAnimationFrame(() => {
      inputElement.focus()
      inputElement.setSelectionRange(nextCursor, nextCursor)
    })
  }

  function renderTemplatePickerLabel(stepIndex: number, fieldKey: UiTemplateFieldKey, label: string) {
    return (
      <div className="ui-template-picker-label inline-flex items-center gap-0">
        <span>{label}</span>
        <Button
          type="link"
          size="small"
          className="ui-template-picker-trigger h-auto whitespace-nowrap p-0 text-xs leading-[18px]"
          icon={<CodeOutlined />}
          onClick={() => setTemplatePickerTarget({ stepIndex, fieldKey })}
        >
          插入变量
        </Button>
      </div>
    )
  }

  return {
    bindTemplateInputRef,
    templatePickerStep,
    templatePickerUsesXpath,
    formatEnvironmentTokenForTarget,
    insertTemplateToken,
    renderTemplatePickerLabel,
  }
}

export function useUiCaseSteps(draft: UiCaseDraft, canWrite: boolean) {
  const { caseForm, setSelectedStepIndex, setCaseDirty, watchedSteps } = draft
  const [expandedIndices, setExpandedIndices] = useState<Set<number>>(() => new Set([0]))
  const [stepTabs, setStepTabs] = useState<Record<number, UiStepTab>>({})
  const templates = useUiStepTemplates(draft)

  function toggleExpand(index: number) {
    setExpandedIndices((prev) => {
      const next = new Set(prev)
      if (next.has(index)) next.delete(index)
      else next.add(index)
      return next
    })
    setSelectedStepIndex(index)
  }

  function expandStep(index: number, tab?: UiStepTab) {
    setExpandedIndices((prev) => (prev.has(index) ? prev : new Set(prev).add(index)))
    if (tab) setStepTabs((prev) => ({ ...prev, [index]: tab }))
    setSelectedStepIndex(index)
  }

  function collapseAll() {
    setExpandedIndices(new Set())
  }

  function setStepTab(index: number, tab: UiStepTab) {
    setStepTabs((prev) => ({ ...prev, [index]: tab }))
  }

  function getSteps(): UiTestStepFormValue[] {
    return ((caseForm.getFieldValue('steps') as UiTestStepFormValue[] | undefined) ?? []).filter(Boolean)
  }

  function commitSteps(nextSteps: UiTestStepFormValue[]) {
    caseForm.setFieldsValue({ steps: nextSteps })
    caseForm.setFields([{ name: 'steps', touched: true }])
    setCaseDirty(true)
  }

  function addStep() {
    if (!canWrite) return
    const nextSteps = [...getSteps(), { enabled: true, continueOnFailure: false }]
    commitSteps(nextSteps)
    const addedIndex = nextSteps.length - 1
    setExpandedIndices((prev) => new Set(prev).add(addedIndex))
    setSelectedStepIndex(addedIndex)
  }

  function insertStepAfter(index: number) {
    if (!canWrite) return
    const steps = getSteps()
    const insertIndex = Math.min(Math.max(0, index + 1), steps.length)
    const nextSteps = [...steps]
    nextSteps.splice(insertIndex, 0, { enabled: true, continueOnFailure: false })
    commitSteps(nextSteps)
    setExpandedIndices((prev) => shiftExpandedAfterInsert(prev, insertIndex))
    setSelectedStepIndex(insertIndex)
  }

  function duplicateStep(index: number) {
    if (!canWrite) return
    const steps = getSteps()
    const source = steps[index]
    if (!source) return
    const copy: UiTestStepFormValue = {
      ...source,
      stepName: source.stepName ? `${source.stepName} (副本)` : '',
      saveTo: source.saveTo?.map((rule) => ({ ...rule })),
    }
    const insertIndex = index + 1
    const nextSteps = [...steps]
    nextSteps.splice(insertIndex, 0, copy)
    commitSteps(nextSteps)
    setExpandedIndices((prev) => shiftExpandedAfterInsert(prev, insertIndex))
    setSelectedStepIndex(insertIndex)
  }

  function reorderStep(fromIndex: number, toIndex: number) {
    if (!canWrite || fromIndex === toIndex) return
    const steps = getSteps()
    if (fromIndex < 0 || fromIndex >= steps.length || toIndex < 0 || toIndex >= steps.length) return
    const nextSteps = [...steps]
    const [moved] = nextSteps.splice(fromIndex, 1)
    nextSteps.splice(toIndex, 0, moved)
    commitSteps(nextSteps)
    setExpandedIndices((prev) => shiftExpandedAfterReorder(prev, fromIndex, toIndex))
    setSelectedStepIndex(toIndex)
  }

  function removeStep(remove: (index: number | number[]) => void, index: number) {
    remove(index)
    setCaseDirty(true)
    setExpandedIndices((prev) => shiftExpandedAfterRemove(prev, index))
    setSelectedStepIndex(Math.max(0, Math.min(index, watchedSteps.length - 2)))
  }

  function selectElementForStep(index: number, locatorType: string, locatorValue: string) {
    caseForm.setFieldValue(['steps', index, 'locatorType'], locatorType)
    caseForm.setFieldValue(['steps', index, 'locatorValue'], locatorValue)
    setCaseDirty(true)
  }

  return {
    expandedIndices,
    stepTabs,
    toggleExpand,
    expandStep,
    collapseAll,
    setStepTab,
    addStep,
    insertStepAfter,
    duplicateStep,
    reorderStep,
    removeStep,
    selectElementForStep,
    ...templates,
  }
}

export type UiCaseSteps = ReturnType<typeof useUiCaseSteps>
