import { Form } from 'antd'
import { useState } from 'react'
import { useProjectAccess } from '@/domain/projects/hooks/useProjectAccess'
import { useZentaoProjectTarget } from '@/features/base-services/api/useZentaoProjectTarget'
import { remoteOptionText, type TargetValues } from '../utils/casePushModel'

/** Form fields, project binding and ZenTao option lists for the import target step. */
export function useCasePushTarget(projectId: string) {
  const [form] = Form.useForm<TargetValues>()
  const { project } = useProjectAccess(projectId)
  const watchedExecution = Form.useWatch('executionId', form)
  const watchedStory = Form.useWatch('storyId', form)
  const watchedProductId = Form.useWatch('productId', form)
  const watchedModuleId = Form.useWatch('moduleId', form)
  const [values, setValues] = useState<TargetValues | null>(null)
  const [advancedOpen, setAdvancedOpen] = useState(false)
  const activeExecution = watchedExecution != null ? String(watchedExecution) : values ? String(values.executionId) : undefined
  const zentao = useZentaoProjectTarget(projectId, true, activeExecution)
  return {
    form,
    project,
    watchedExecution,
    watchedStory,
    values,
    setValues,
    advancedOpen,
    setAdvancedOpen,
    zentao,
    executionOptions: zentao.executionOptions.map(option => ({ ...option, value: Number(option.value) })),
    storyOptions: zentao.storyOptions.map(option => ({ ...option, value: Number(option.value) })),
    productIdValue: watchedProductId ?? values?.productId ?? 1,
    moduleIdValue: watchedModuleId ?? values?.moduleId ?? 0,
    executionText: remoteOptionText(zentao.executionOptions, values?.executionId),
    storyText: remoteOptionText(zentao.storyOptions, values?.storyId),
  }
}

export type CasePushTargetState = ReturnType<typeof useCasePushTarget>
