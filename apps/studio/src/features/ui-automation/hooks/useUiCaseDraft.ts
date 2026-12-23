import { Form } from 'antd'
import { useState } from 'react'
import type { UiTemplateFieldKey } from '../utils/detailView'
import type { UiTestCaseFormValues, UiTestStepFormValue } from '../utils/uiTestCaseEditor'

export function useUiCaseDraft() {
  const [caseDirty, setCaseDirty] = useState(false)
  const [selectedStepIndex, setSelectedStepIndex] = useState(0)
  const [templatePickerTarget, setTemplatePickerTarget] = useState<{ stepIndex: number; fieldKey: UiTemplateFieldKey } | null>(null)
  const [caseForm] = Form.useForm<UiTestCaseFormValues>()
  const watchedSteps: UiTestStepFormValue[] = Form.useWatch('steps', { form: caseForm, preserve: true }) ?? []
  return {
    caseDirty, setCaseDirty, selectedStepIndex, setSelectedStepIndex, templatePickerTarget, setTemplatePickerTarget,
    caseForm, watchedSteps,
  }
}

export type UiCaseDraft = ReturnType<typeof useUiCaseDraft>
