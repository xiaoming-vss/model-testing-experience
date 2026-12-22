import { CodeOutlined } from '@ant-design/icons'
import { Button, type InputRef } from 'antd'
import { useRef, useState } from 'react'

import { type UiTemplateFieldKey } from '../utils/detailView'
import { type UiTestStepFormValue } from '../utils/uiTestCaseEditor'
import type { UiCaseDraft } from './useUiCaseDraft'

export function useUiCaseSteps(
  draft: UiCaseDraft,
  canWrite: boolean,
) {
  const { caseForm, selectedStepIndex, setSelectedStepIndex, setCaseDirty, isCreatingCase, setDraftCaseValues,
    templatePickerTarget, setTemplatePickerTarget, watchedSteps } = draft
  const [stepConfigHost, setStepConfigHost] = useState<HTMLDivElement | null>(null)
  const [stepConfigTab, setStepConfigTab] = useState<'basic' | 'extract'>('basic')
  const templateInputRefs = useRef<Record<string, InputRef | null>>({})
  // 流程末尾的“+”卡片把步骤追加到当前用例，右侧步骤配置负责填写内容。
  function addStep() {
    const steps = ((caseForm.getFieldValue('steps') as UiTestStepFormValue[] | undefined) ?? []).filter(Boolean)
    const nextSteps = [...steps, { enabled: true, continueOnFailure: false }]
    caseForm.setFieldsValue({ steps: nextSteps })
    caseForm.setFields([{ name: 'steps', touched: true }])
    setCaseDirty(true)
    setSelectedStepIndex(nextSteps.length - 1)
    if (isCreatingCase) {
      setDraftCaseValues((current) => (current ? { ...current, steps: nextSteps } : current))
    }
  }

  function removeStep(remove: (index: number | number[]) => void, index: number) {
    remove(index)
    setCaseDirty(true)
    setSelectedStepIndex(Math.max(0, Math.min(index, watchedSteps.length - 2)))
  }

  function getTemplateRefKey(stepIndex: number, fieldKey: UiTemplateFieldKey) {
    return `${stepIndex}:${fieldKey}`
  }

  function bindTemplateInputRef(stepIndex: number, fieldKey: UiTemplateFieldKey) {
    return (instance: InputRef | null) => {
      templateInputRefs.current[getTemplateRefKey(stepIndex, fieldKey)] = instance
    }
  }

  // XPath 定位里的变量必须带 |xpath，插入时直接生成执行器能用的形式。
  const templatePickerStep = templatePickerTarget
    ? watchedSteps[templatePickerTarget.stepIndex]
    : undefined
  const templatePickerUsesXpath =
    templatePickerTarget?.fieldKey === 'locatorValue' && templatePickerStep?.locatorType === 'xpath'

  function formatEnvironmentTokenForTarget(name: string) {
    if (name === 'baseUrl') return '{{baseUrl}}'
    return templatePickerUsesXpath ? `{{${name}|xpath}}` : `{{${name}}}`
  }

  function insertTemplateToken(stepIndex: number, fieldKey: UiTemplateFieldKey, token: string) {
    const path: ['steps', number, UiTemplateFieldKey] = ['steps', stepIndex, fieldKey]
    const currentValue = (caseForm.getFieldValue(path) as string | undefined) ?? ''
    const inputRef = templateInputRefs.current[getTemplateRefKey(stepIndex, fieldKey)]
    const inputElement = inputRef?.input ?? null

    if (!inputElement) {
      caseForm.setFieldValue(path, `${currentValue}${token}`)
      setTemplatePickerTarget(null)
      return
    }

    const selectionStart = inputElement.selectionStart ?? currentValue.length
    const selectionEnd = inputElement.selectionEnd ?? currentValue.length
    const nextValue = `${currentValue.slice(0, selectionStart)}${token}${currentValue.slice(selectionEnd)}`
    const nextCursor = selectionStart + token.length

    caseForm.setFieldValue(path, nextValue)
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

  function applyStepFlowOrder(order: string[]) {
    if (!canWrite) return
    const steps = caseForm.getFieldValue('steps') as UiTestStepFormValue[] | undefined
    if (!steps || order.length !== steps.length) return
    const nextSteps = order.map((id) => steps[Number(id)])
    if (nextSteps.some((step) => !step)) return
    caseForm.setFieldsValue({ steps: nextSteps })
    caseForm.setFields([{ name: 'steps', touched: true }])
    setCaseDirty(true)
    if (isCreatingCase) setDraftCaseValues((current) => current ? { ...current, steps: nextSteps } : current)
    const nextSelectedIndex = order.indexOf(String(selectedStepIndex))
    setSelectedStepIndex(Math.max(0, nextSelectedIndex))
  }

  return {
    stepConfigHost, setStepConfigHost, stepConfigTab, setStepConfigTab, templateInputRefs,
    addStep, removeStep, getTemplateRefKey, bindTemplateInputRef, templatePickerStep,
    templatePickerUsesXpath, formatEnvironmentTokenForTarget, insertTemplateToken, renderTemplatePickerLabel,
    applyStepFlowOrder,
  }
}

export type UiCaseSteps = ReturnType<typeof useUiCaseSteps>
