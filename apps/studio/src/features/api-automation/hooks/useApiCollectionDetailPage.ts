import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Form } from 'antd'
import type { InputRef } from 'antd'
import { useEffect, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { useProjectAccess } from '@/domain/projects/hooks/useProjectAccess'
import { isRunPollingStatus } from '@/domain/runs/status'
import { api, type ApiCase } from '@/services/api'
import type { ListResponse } from '@/shared/api/request'
import type { JsonEditorRef } from '@/shared/components/JsonEditor/JsonEditor'
import { goBackOrFallback } from '@/shared/utils/backNavigation'
import {
  applyConfirmedCaseInvalidation,
  isCaseInvalidated,
  type CaseInvalidationFilter,
} from '@/shared/utils/caseInvalidation'
import { message } from '@/shared/utils/feedback'
import {
  formatTime,
  getErrorMessage,
  normalizeEnvironmentId,
  pickUpdatedAt,
} from '@/utils/format'
import {
  EMPTY_API_CASES,
  buildApiCaseUpdatePayload,
  getCaseId,
  type ApiCaseFormValues,
} from '../utils/apiCaseEditor'
import { useApiCaseImport } from './useApiCaseImport'
import { useApiCaseState } from './useApiCaseState'
import { useApiCollectionData } from './useApiCollectionData'
import { useApiCollectionRunReport } from './useApiCollectionRunReport'
import { useApiEditorSplitter } from './useApiEditorSplitter'
import { useApiEnvVarPicker } from './useApiEnvVarPicker'
import { useApiExecution } from './useApiExecution'
import { useApiRuleEditing } from './useApiRuleEditing'

export function useApiCollectionDetailPage() {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const { collectionId = '' } = useParams()
  const [selectedCaseId, setSelectedCaseId] = useState('')
  const [invalidatedFilter, setInvalidatedFilter] = useState<CaseInvalidationFilter>('all')
  const [caseStatusOpen, setCaseStatusOpen] = useState(false)
  const [selectedEnvironmentId, setSelectedEnvironmentId] = useState<string | undefined>(undefined)
  const [environmentPopoverOpen, setEnvironmentPopoverOpen] = useState(false)
  const [caseForm] = Form.useForm<ApiCaseFormValues>()
  const pathInputRef = useRef<InputRef | null>(null)
  const bodyJsonEditorRef = useRef<JsonEditorRef | null>(null)

  const data = useApiCollectionData({ collectionId, selectedEnvironmentId, selectedCaseId })
  const cases = data.casesQuery.data ?? EMPTY_API_CASES
  const { can } = useProjectAccess(data.projectId ?? '')
  const rules = useApiRuleEditing({ activeCaseId: data.activeCaseId })
  const execution = useApiExecution({ collectionId })
  const caseState = useApiCaseState({
    collectionId,
    cases,
    caseForm,
    can,
    activeCaseId: data.activeCaseId,
    selectedCaseId,
    setSelectedCaseId,
    invalidatedFilter,
  })
  const caseImport = useApiCaseImport({ collectionId })
  const envPicker = useApiEnvVarPicker({
    caseForm,
    resolvedEnvironmentId: data.resolvedEnvironmentId,
    environmentVars: data.environmentVars,
    environmentVarsQuery: data.environmentVarsQuery,
    bodyJsonEditorRef,
  })
  const splitter = useApiEditorSplitter({ hasRunResult: Boolean(execution.runResult) })

  const setExecutionRunResult = execution.setRunResult
  const setActiveApiCaseRunId = execution.setActiveApiCaseRunId
  const setRunResultView = execution.setRunResultView
  const resetApiCaseRunStatus = execution.resetApiCaseRunStatus
  const setSelectedCollectionRunId = execution.setSelectedCollectionRunId
  const setCollectionRunReportOpen = execution.setCollectionRunReportOpen
  const setCollectionRunHistoryOpen = execution.setCollectionRunHistoryOpen
  const setActivePollingCollectionRunId = execution.setActivePollingCollectionRunId
  const resetActiveCollectionRunStatus = execution.resetActiveCollectionRunStatus

  useEffect(() => {
    setSelectedEnvironmentId(undefined)
    setExecutionRunResult(null)
    setActiveApiCaseRunId('')
    setRunResultView('response')
    resetApiCaseRunStatus()
  }, [collectionId, resetApiCaseRunStatus, setActiveApiCaseRunId, setExecutionRunResult, setRunResultView])

  useEffect(() => {
    setSelectedCollectionRunId('')
    setCollectionRunReportOpen(false)
    setCollectionRunHistoryOpen(false)
    setActivePollingCollectionRunId('')
    resetActiveCollectionRunStatus()
  }, [collectionId, resetActiveCollectionRunStatus, setActivePollingCollectionRunId, setCollectionRunHistoryOpen, setCollectionRunReportOpen, setSelectedCollectionRunId])

  function handleSelectEnvironment(nextEnvironmentId: string) {
    if (data.environments.some(item => normalizeEnvironmentId(item) === nextEnvironmentId)) {
      setSelectedEnvironmentId(nextEnvironmentId)
    }
    setEnvironmentPopoverOpen(false)
  }

  async function handleSendRequest() {
    try {
      if (!data.resolvedEnvironmentId) {
        message.warning('请先选择可用环境')
        return
      }

      if (caseState.isCreatingCase) {
        message.warning('请先保存用例后再发送')
        return
      }

      if (!caseState.editingCase || getCaseId(caseState.editingCase) !== data.activeCaseId) {
        message.warning('用例详情加载中，请稍后再试')
        return
      }

      await caseForm.validateFields()
      const latestCase = queryClient.getQueryData<ListResponse<ApiCase>>(['apiCases', collectionId])
        ?.find(item => getCaseId(item) === data.activeCaseId)
      if (!latestCase || isCaseInvalidated(latestCase)) {
        message.warning('当前用例不可发送，请确认用例有效')
        return
      }
      const values = caseState.getCompleteCaseFormValues()
      if (values.bodyType === 'multipart' && (values.files ?? []).some((item) => !item.fileId?.trim())) {
        message.warning('请先绑定全部 multipart 文件字段后再发送')
        return
      }
      const payload = buildApiCaseUpdatePayload(latestCase, values)

      if (Object.keys(payload).length > 0) {
        message.warning('当前有未保存修改，请先保存后再发送')
        return
      }

      await execution.runApiCaseMutation.mutateAsync({ caseId: data.activeCaseId, environmentId: data.resolvedEnvironmentId })
    } catch (error) {
      if (error instanceof Error) {
        message.error(getErrorMessage(error))
      }
      // validation errors are shown by the form
    }
  }

  async function handleRunCollection() {
    if (!collectionId) return
    if (!data.resolvedEnvironmentId) {
      message.warning('请先选择可用环境')
      return
    }
    if (!cases.some((item) => !isCaseInvalidated(item))) {
      message.warning('当前 Collection 没有有效用例，失效用例不会参与运行')
      return
    }
    const unbound = cases.filter((item) => !isCaseInvalidated(item)
      && item.bodyType === 'multipart'
      && (item.files ?? []).some((file) => !file.fileId?.trim()))
    if (unbound.length > 0) {
      message.warning(`以下用例还有未绑定的测试文件：${unbound.map((item) => item.name).join('、')}`)
      return
    }

    try {
      await execution.runApiCollectionMutation.mutateAsync({
        collectionId,
        environmentId: data.resolvedEnvironmentId,
      })
    } catch (error) {
      message.error(getErrorMessage(error))
    }
  }

  const batchInvalidateCasesMutation = useMutation({
    mutationFn: ({ caseIds, invalidated }: { caseIds: string[]; invalidated: boolean }) =>
      api.batchInvalidateApiCases(data.projectId!, caseIds, invalidated),
    onSuccess: (result, { invalidated }) => {
      message.success(
        invalidated
          ? `已标记失效 ${result?.updatedCount ?? 0} 条用例`
          : `已恢复有效 ${result?.updatedCount ?? 0} 条用例`,
      )
      applyConfirmedCaseInvalidation<ApiCase>(queryClient, ['apiCases', collectionId], result.caseIds, invalidated, getCaseId)
      setCaseStatusOpen(false)
    },
    onError: (error) => message.error(getErrorMessage(error)),
  })

  const runReport = useApiCollectionRunReport({
    collectionId,
    queryClient,
    environments: data.environments,
    collectionName: data.collectionQuery.data?.name || 'API测试集',
    execution,
  })

  const runResultStatus = execution.runResult?.status ?? (execution.runResult ? (execution.runResult.success ? 'success' : 'failed') : undefined)
  const isApiCaseRunInProgress = isRunPollingStatus(runResultStatus)
  const postOperationCount = rules.assertRules.length + rules.extractRules.length

  const isSelectedCaseReady = caseState.isCreatingCase || Boolean(
    caseState.selectedCase && caseState.editingCase && getCaseId(caseState.editingCase) === data.activeCaseId,
  )

  return {
    collectionId,
    navigate,
    queryClient,
    invalidatedFilter,
    setInvalidatedFilter,
    caseStatusOpen,
    setCaseStatusOpen,
    batchInvalidateCasesMutation,
    selectedEnvironmentId,
    environmentPopoverOpen,
    setEnvironmentPopoverOpen,
    caseForm,
    pathInputRef,
    bodyJsonEditorRef,
    cases,
    ...data,
    can,
    ...rules,
    ...execution,
    ...caseState,
    ...caseImport,
    ...envPicker,
    envVarPicker: envPicker,
    ...splitter,
    handleSelectEnvironment,
    handleSendRequest,
    handleRunCollection,
    ...runReport,
    runResultStatus,
    isApiCaseRunInProgress,
    postOperationCount,
    isSelectedCaseReady,
    updatedAtText: data.collectionQuery.data ? formatTime(pickUpdatedAt(data.collectionQuery.data)) : '-',
    onBack: () => goBackOrFallback(navigate, '/testing?tab=api'),
    selectedCaseCount: cases.length,
  } as const
}

export type ApiCollectionDetailPageModel = ReturnType<typeof useApiCollectionDetailPage>
