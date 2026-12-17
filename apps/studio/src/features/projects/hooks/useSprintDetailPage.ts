import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import dayjs, { type Dayjs } from 'dayjs'
import { useMemo, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { useLocalDate } from '@/domain/projects/hooks/useLocalDate'
import { useSprintBoundaryRefresh } from '@/domain/projects/hooks/useSprintBoundaryRefresh'
import type { Sprint } from '@/domain/projects/types'
import { api, listItems, listTotal } from '@/services/api'
import { message } from '@/shared/utils/feedback'
import { getErrorMessage } from '@/utils/format'
import { normalizeDailyMetrics } from '../utils/sprintMetrics'
import { useQueryErrorToast } from './useQueryErrorToast'
import { useSprintReports } from './useSprintReports'

export type UseSprintDetailOptions = {
  projectId?: string
  sprintId?: string
  sprint?: Sprint
  enabled?: boolean
}

export function useSprintDetailPage(options?: UseSprintDetailOptions) {
  const params = useParams()
  const routeProjectId = options?.projectId ?? params.projectId ?? ''
  const sprintId = options?.sprintId ?? params.sprintId ?? ''
  const isEmbedded = options !== undefined
  const activeEnabled = options?.enabled ?? true
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const [historyDateRange, setHistoryDateRange] = useState<[Dayjs, Dayjs]>(() => [dayjs().subtract(6, 'day'), dayjs()])

  const sprintQuery = useQuery({
    queryKey: ['sprint', sprintId],
    queryFn: () => api.getSprint(sprintId),
    enabled: Boolean(sprintId) && activeEnabled && !options?.sprint,
    initialData: options?.sprint,
  })
  const resolvedSprint = options?.sprint ?? sprintQuery.data
  const projectId = resolvedSprint?.projectId || (isEmbedded ? routeProjectId : '')
  const projectMismatch = Boolean(!isEmbedded && routeProjectId && projectId && routeProjectId !== projectId)
  const projectScopeError = isEmbedded
    ? undefined
    : sprintQuery.error ?? (projectMismatch
      ? new Error('迭代所属项目与访问路径不一致')
      : sprintQuery.isSuccess && !projectId ? new Error('无法确认迭代所属项目') : undefined)
  const sprintForBoundaryRefresh = useMemo(() => (resolvedSprint ? [resolvedSprint] : []), [resolvedSprint])
  useSprintBoundaryRefresh({
    sprints: sprintForBoundaryRefresh,
    enabled: Boolean(sprintId) && activeEnabled && !isEmbedded,
    refresh: sprintQuery.refetch,
  })
  const metricsRange = useMemo(() => {
    const [start, end] = historyDateRange
    const startDate = start.format('YYYY-MM-DD')
    const endDate = end.format('YYYY-MM-DD')
    return { startDate, endDate }
  }, [historyDateRange])
  const todayDate = useLocalDate()
  const scopedEnabled = Boolean(activeEnabled && sprintId && projectId && !projectScopeError)

  const currentMetricsQuery = useQuery({
    queryKey: ['sprintDailyMetricsByDate', sprintId, todayDate],
    queryFn: () => api.getSprintDailyMetricsByDate(sprintId, todayDate),
    enabled: scopedEnabled,
  })
  const historyMetricsQuery = useQuery({
    queryKey: ['sprintDailyMetrics', sprintId, metricsRange.startDate, metricsRange.endDate],
    queryFn: () => api.getSprintDailyMetrics(sprintId, metricsRange),
    enabled: scopedEnabled,
  })
  const testOrdersQuery = useQuery({
    queryKey: ['sprintDetailTestOrders', projectId, sprintId],
    queryFn: () => api.getProjectTestOrders(projectId, { sprintId, page: 1, pageSize: 5 }),
    enabled: scopedEnabled,
  })
  const requirementsQuery = useQuery({
    queryKey: ['sprintDetailRequirements', sprintId],
    queryFn: () => api.getRequirements(sprintId, { page: 1, pageSize: 5 }),
    enabled: scopedEnabled,
  })

  const generateMetricsMutation = useMutation({
    mutationFn: async () => {
      return api.generateSprintDailyMetrics(sprintId, todayDate)
    },
    onSuccess: () => {
      message.success('已生成最新统计快照')
      queryClient.invalidateQueries({ queryKey: ['sprintDailyMetricsByDate', sprintId, todayDate] })
      queryClient.invalidateQueries({ queryKey: ['sprintDailyMetrics', sprintId] })
      if (projectId) queryClient.invalidateQueries({ queryKey: ['sprints', projectId] })
    },
    onError: (error) => {
      const content = getErrorMessage(error)
      if (content === '已取消操作' || content === '页面已关闭') return
      message.error(content)
    },
  })

  const sprintName = resolvedSprint?.name ?? '迭代详情'
  const latestMetrics = normalizeDailyMetrics(currentMetricsQuery.data)
  const historyMetrics = listItems(historyMetricsQuery.data).map(normalizeDailyMetrics)
  const testOrders = listItems(testOrdersQuery.data)
  const testOrdersTotal = listTotal(testOrdersQuery.data)
  const requirements = listItems(requirementsQuery.data)
  const requirementsTotal = listTotal(requirementsQuery.data)
  useQueryErrorToast(scopedEnabled ? currentMetricsQuery.error : null, `sprint-metrics-${sprintId}`)
  useQueryErrorToast(scopedEnabled ? historyMetricsQuery.error : null, `sprint-history-${sprintId}`)

  const reports = useSprintReports({
    projectId: scopedEnabled ? projectId : '',
    sprintId: scopedEnabled ? sprintId : '',
    todayDate,
    metricsLoading: currentMetricsQuery.isLoading,
    metricsError: currentMetricsQuery.error,
    metricsHasData: Boolean(currentMetricsQuery.data),
  })

  return {
    routeProjectId,
    sprintId,
    navigate,
    sprintQuery,
    resolvedSprint,
    projectId,
    projectScopeError,
    historyDateRange,
    setHistoryDateRange,
    todayDate,
    currentMetricsQuery,
    historyMetricsQuery,
    generateMetricsMutation,
    sprintName,
    latestMetrics,
    historyMetrics,
    testOrders,
    testOrdersTotal,
    testOrdersLoading: testOrdersQuery.isLoading,
    requirements,
    requirementsTotal,
    requirementsLoading: requirementsQuery.isLoading,
    ...reports,
  } as const
}

export type SprintDetailPageModel = ReturnType<typeof useSprintDetailPage>
