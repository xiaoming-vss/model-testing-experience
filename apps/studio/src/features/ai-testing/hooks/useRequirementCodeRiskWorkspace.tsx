import { useMutation, useQueries, useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useRef, useState } from 'react'
import { listTotal } from '@/shared/api/request'
import { listItems } from '@/services/api'
import { aiTestingApi } from '../api/aiTesting.api'
import { generationCandidatesApi } from '../api/generationCandidates.api'
import { interfaceLibraryApi } from '@/features/interface-library/api/interfaceLibrary.api'
import { message } from '@/shared/utils/feedback'
import { randomId } from '@/shared/utils/crypto'
import { getErrorMessage } from '@/utils/format'
import { RUN_HISTORY_POLL_INTERVAL } from '@/domain/runs/polling'
import type { ExecutionConfigResult } from './useExecutionConfig'
import { isApiCaseGenerateTaskRunInProgress } from '../utils/taskStatus'
import type { CodeRiskTaskRun } from '../types'

/** 单个任务的运行摘要一次取满；超出后仅计数准确，明细仍可在任务详情查看。 */
const RUNS_PAGE_SIZE = 100

function getRunSortTime(run: CodeRiskTaskRun) {
  const time = new Date(run.createdAt || run.startedAt || run.updatedAt || '').getTime()
  return Number.isNaN(time) ? 0 : time
}

/**
 * 需求详情「代码风险」弹窗的数据源：运行记录按需求聚合展示，首次运行自动创建
 * 绑定当前需求的任务，不提供新建任务表单。弹窗未打开时不读取任务、运行和仓库关联。
 */
export function useRequirementCodeRiskWorkspace(requirementId: string, projectId: string, active: boolean) {
  const client = useQueryClient()
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(20)
  const [selectedRunId, setSelectedRunId] = useState<string>()
  const requestId = useRef<{ taskId: string; options: string; id: string } | undefined>(undefined)
  const currentMaterialQuery = useQuery({
    queryKey: ['candidateWorkflow', requirementId, 'requirement_analysis', 'extracting_text', 'current'],
    queryFn: () => generationCandidatesApi.current(requirementId, 'requirement_analysis', 'extracting_text'),
    enabled: active && Boolean(requirementId),
  })
  const [runModalOpen, setRunModalOpen] = useState(false)
  const currentMaterialReason = currentMaterialQuery.isPending ? '正在读取当前材料…'
    : currentMaterialQuery.error ? '当前材料读取失败'
    : !currentMaterialQuery.data?.candidateId || currentMaterialQuery.data.invalidatedAt
      ? '请先采用有效的材料整理结果' : undefined

  const tasksQuery = useQuery({
    queryKey: ['codeRiskTasks', projectId, requirementId],
    queryFn: () =>
      aiTestingApi.getCodeRiskTasks(projectId, {
        requirementId,
        page: 1,
        pageSize: 100,
      }),
    enabled: active && Boolean(projectId),
  })
  // Requirement-scoped task counts are small; the server filter avoids project-wide reads.
  const requirementTasks = listItems(tasksQuery.data)
    .sort((left, right) => new Date(left.createdAt ?? 0).getTime() - new Date(right.createdAt ?? 0).getTime())
    .reverse()
  const bindingsQuery = useQuery({
    queryKey: ['requirementSoftwareRepositories', requirementId],
    queryFn: () => interfaceLibraryApi.getRequirementSoftwareRepositories(requirementId),
    enabled: active && Boolean(requirementId),
  })
  const bindings = listItems(bindingsQuery.data)
  const hasRunnableBindings = bindingsQuery.data
    ? bindings.some(
        binding => binding.branch.trim() && binding.baselineBranch.trim(),
      )
    : true

  const runsQueries = useQueries({
    queries: requirementTasks.map(task => ({
      queryKey: ['codeRiskTaskRuns', task.taskId, 1, RUNS_PAGE_SIZE],
      queryFn: () => aiTestingApi.getCodeRiskTaskRuns(task.taskId!, { page: 1, pageSize: RUNS_PAGE_SIZE }),
      enabled: active && Boolean(task.taskId),
      refetchInterval: active ? RUN_HISTORY_POLL_INTERVAL : false,
    })),
  })
  const runs = runsQueries.flatMap(query => listItems(query.data)).sort((left, right) => getRunSortTime(right) - getRunSortTime(left))
  const total = runsQueries.reduce((sum, query) => sum + listTotal(query.data), 0)
  const runsLoading = runsQueries.some(query => query.isPending)
  const runsFetching = runsQueries.some(query => query.isFetching)
  const runsError = runsQueries.find(query => query.error)?.error ?? tasksQuery.error
  const latestRun = runs[0]
  const runInProgress = isApiCaseGenerateTaskRunInProgress(latestRun?.status)

  useEffect(() => {
    const last = Math.max(1, Math.ceil(total / pageSize))
    if (total && page > last) setPage(last)
  }, [total, page, pageSize])

  const pagedRows = runs.slice((page - 1) * pageSize, page * pageSize)
  const refresh = useCallback(() => {
    void client.invalidateQueries({ queryKey: ['codeRiskTasks', projectId] })
    void client.invalidateQueries({ queryKey: ['requirementSoftwareRepositories', requirementId] })
    void client.invalidateQueries({ queryKey: ['codeRiskTaskRuns'] })
    // 统一 AI 测试列表用的是项目级最新运行摘要，发起或刷新后一并失效。
    void client.invalidateQueries({ queryKey: ['codeRiskTaskLatestRuns'] })
  }, [client, projectId, requirementId])

  const start = useMutation({
    mutationFn: async ({ connectionId, instruction, gitlabConnectionIds = {} }: ExecutionConfigResult) => {
      let taskId = requirementTasks[0]?.taskId
      if (!taskId) {
        const task = await aiTestingApi.createCodeRiskTask(projectId, { requirementId })
        if (!task.taskId) throw new Error('创建代码风险分析任务失败，请重试')
        taskId = task.taskId
        await client.invalidateQueries({ queryKey: ['codeRiskTasks', projectId] })
      }
      const options = JSON.stringify({
        connectionId,
        instruction,
        gitlabConnectionIds: Object.entries(gitlabConnectionIds).sort(([a], [b]) => a.localeCompare(b)),
      })
      if (requestId.current?.taskId !== taskId || requestId.current.options !== options) requestId.current = { taskId, options, id: randomId() }
      return aiTestingApi.runCodeRiskTask(taskId, {
        llmConnectionId: connectionId,
        instruction: instruction || undefined,
        triggerType: 'manual',
        gitlabConnectionIds,
        requestId: requestId.current.id,
      })
    },
    onSuccess: run => {
      setRunModalOpen(false)
      requestId.current = undefined
      setSelectedRunId(run.runId)
      setPage(1)
      refresh()
      message.success('已发起分析')
    },
    onError: reason => message.error(getErrorMessage(reason)),
  })

  const remove = useMutation({
    mutationFn: (runId: string) => aiTestingApi.deleteCodeRiskRun(runId),
    onSuccess: (_data, runId) => {
      setSelectedRunId(previous => previous === runId ? undefined : previous)
      refresh()
      message.success('运行记录已删除')
    },
    onError: reason => message.error(getErrorMessage(reason)),
  })

  const busy = start.isPending || remove.isPending
  const runDisabledReason = tasksQuery.isPending || bindingsQuery.isPending ? '正在读取运行信息，请稍候。'
    : !hasRunnableBindings
      ? bindings.length > 0
        ? '需求关联的软件仓库缺少工作分支或基线分支，请重新设置分支后再运行。'
        : '该需求未关联软件仓库，请先在需求列表完成「关联软件仓库」。'
    : busy ? '正在处理当前操作，请完成后再运行。'
    : runInProgress ? '当前任务尚未结束，请完成当前运行后再试。'
    : undefined

  return {
    page, pageSize, setPage, setPageSize,
    pagedRows, total,
    selectedRunId, setSelectedRunId, runsLoading, runsFetching, runsError,
    runDisabledReason, start, remove, refresh,
    bindings, bindingsLoading: bindingsQuery.isPending, bindingsError: bindingsQuery.error,
    currentMaterialAvailable: !currentMaterialReason, currentMaterialReason,
    currentMaterialError: currentMaterialQuery.error, currentMaterialLoading: currentMaterialQuery.isPending,
    projectId, runModalOpen, openRunModal: () => setRunModalOpen(true), closeRunModal: () => setRunModalOpen(false),
  }
}

export type RequirementCodeRiskWorkspace = ReturnType<typeof useRequirementCodeRiskWorkspace>
