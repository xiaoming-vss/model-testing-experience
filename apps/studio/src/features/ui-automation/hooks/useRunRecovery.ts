import { useMutation } from '@tanstack/react-query'

import { api, ApiError, type UiMissingVariable } from '@/services/api'
import { message } from '@/shared/utils/feedback'
import { getErrorMessage } from '@/utils/format'
import type { UiEnvironment } from './useUiEnvironment'

export function useRunRecovery(environment: UiEnvironment) {
  const { queryClient, resolvedEnvironmentId, projectId, missingEnvironmentNames,
    missingValues, setMissingValues, setMissingVariables } = environment
  function handleRunError(error: Error) {
    if (error instanceof ApiError) {
      const missing = (error.data as { missingVariables?: UiMissingVariable[] } | undefined)
        ?.missingVariables
      if (missing?.length) {
        setMissingVariables(missing)
        setMissingValues({})
        return
      }
    }
    message.error(getErrorMessage(error))
  }

  function closeMissingVariablesModal() {
    setMissingVariables([])
    setMissingValues({})
  }

  const saveMissingVariablesMutation = useMutation({
    mutationFn: async () => {
      if (!resolvedEnvironmentId) {
        throw new Error('请先选择 UI 环境')
      }
      for (const name of missingEnvironmentNames) {
        const value = missingValues[name]
        if (value === undefined) {
          throw new Error(`请填写变量 ${name}`)
        }
        await api.createApiEnvironmentVar(resolvedEnvironmentId, { varKey: name, value })
      }
    },
    onSuccess: () => {
      message.success('变量已补充，正在重新校验')
      setMissingVariables([])
      setMissingValues({})
      queryClient.invalidateQueries({ queryKey: ['testEnvironments', projectId, 'ui'] })
      if (resolvedEnvironmentId) {
        queryClient.invalidateQueries({ queryKey: ['apiEnvironmentVars', resolvedEnvironmentId] })
      }
    },
    onError: (error) => message.error(getErrorMessage(error)),
  })

  return { ...environment, saveMissingVariablesMutation, closeMissingVariablesModal, handleRunError }
}
