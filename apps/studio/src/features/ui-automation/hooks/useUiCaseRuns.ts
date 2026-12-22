import { useMutation } from '@tanstack/react-query'

import { isRunPollingStatus } from '@/domain/runs/status'
import { api, ApiError, type UiMissingVariable } from '@/services/api'
import { message } from '@/shared/utils/feedback'
import { getErrorMessage } from '@/utils/format'
import { formatUiRunRelativeTime } from '../utils/detailRunView'
import { getUiTestSuiteRunId } from '../utils/runHelpers'
import { useUiSuiteRuns } from './useUiSuiteRuns'
import type { UiCaseSuite } from './useUiCaseSuite'
import type { UiCaseDraft } from './useUiCaseDraft'

import { useUiCaseDebug } from './useUiCaseDebug'

export function useUiCaseRuns(
  suite: UiCaseSuite,
  draft: UiCaseDraft,
) {
  const { suiteId, queryClient, resolvedEnvironmentId, projectId, uiTestCases, missingEnvironmentNames,
    missingValues, setMissingValues, setMissingVariables, lastRunAction, setLastRunAction } = suite
  const { activeCaseId, isCreatingCase, hasUnsavedCaseChanges } = draft
  const { openCreatedRun, runningSuiteItems, latestSuiteRun, view: suiteRuns } = useUiSuiteRuns(suiteId)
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

  const debug = useUiCaseDebug(suite, activeCaseId, handleRunError)
  const { currentRun, startDebug } = debug
  const runSuiteMutation = useMutation({
    mutationFn: () => {
      if (!suiteId) {
        throw new Error('未找到可运行的 UI测试集')
      }
      if (!resolvedEnvironmentId) {
        throw new Error('请先选择 UI 环境')
      }

      return api.runUiTestSuite(suiteId, { environmentId: resolvedEnvironmentId })
    },
    onError: handleRunError,
    onSuccess: (runRecord) => {
      const suiteRunId = getUiTestSuiteRunId(runRecord)
      if (!suiteRunId) {
        message.error('未获取到运行记录 ID')
        return
      }

      openCreatedRun(suiteRunId)
      message.success(isRunPollingStatus(runRecord.status) ? '已开始运行测试集' : '测试集运行记录已创建')
    },
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: ['uiTestSuiteRuns', suiteId] })
    },
  })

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
      if (lastRunAction === 'suite') {
        runSuiteMutation.mutate()
      } else if (lastRunAction === 'debug') {
        startDebug()
      }
    },
    onError: (error) => message.error(getErrorMessage(error)),
  })

  function handleDebugRun() {
    if (!activeCaseId || isCreatingCase) return
    if (!resolvedEnvironmentId) {
      message.warning('请先选择 UI 环境')
      return
    }

    if (hasUnsavedCaseChanges) {
      message.warning('当前页面还有未保存修改，调试运行会基于最近一次保存的用例内容。')
    }

    setLastRunAction('debug')
    startDebug()
  }

  function handleRunSuite() {
    if (!suiteId || uiTestCases.length === 0) return
    if (!resolvedEnvironmentId) {
      message.warning('请先选择 UI 环境')
      return
    }

    if (hasUnsavedCaseChanges) {
      message.warning('当前页面还有未保存修改，正式运行会基于最近一次保存的用例内容。')
    }

    setLastRunAction('suite')
    runSuiteMutation.mutate()
  }

  const runningCaseIds = runningSuiteItems.filter((item) => item.status === 'running' && item.caseId).map((item) => item.caseId!)
  const runningSuiteCase = runningSuiteItems.find((item) => item.caseId === activeCaseId && item.status === 'running')
  const runningStepResults = runningSuiteCase?.stepResults ?? (currentRun?.status === 'running' ? currentRun.stepResults : undefined) ?? []
  const runningStepIds = runningStepResults.filter((step) => step.status === 'running' && typeof step.orderNo === 'number' && step.orderNo > 0).map((step) => String(step.orderNo! - 1))
  const lastRunText = formatUiRunRelativeTime(latestSuiteRun?.startedAt || latestSuiteRun?.createdAt || latestSuiteRun?.updatedAt)

  return {
    ...suiteRuns, ...debug, runSuiteMutation, saveMissingVariablesMutation, handleRunError,
    closeMissingVariablesModal, handleDebugRun, handleRunSuite, runningSuiteItems, runningCaseIds,
    runningSuiteCase, runningStepResults, runningStepIds, lastRunText,
  }
}

export type UiCaseRuns = ReturnType<typeof useUiCaseRuns>
