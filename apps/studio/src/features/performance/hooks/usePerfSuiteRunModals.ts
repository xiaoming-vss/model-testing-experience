import { useEffect, useMemo, useState } from 'react'
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { PERF_RUN_POLL_INTERVAL } from '@/domain/runs/polling'
import { api, listItems, listTotal } from '@/services/api'
import { message } from '@/shared/utils/feedback'
import { getErrorMessage } from '@/utils/format'
import type { PerfRunStatus, PerfSuiteRun, PerfSuiteRunSummary } from '../types'
import { isPerfRunActive } from '../utils/perf'

const HISTORY_PAGE_SIZE = 10

type Options = {
  projectId?: string
  suiteId: string
  initialSuiteRunId?: string
  onClearInitialSuiteRunId?: () => void
}

export function usePerfSuiteRunModals({
  projectId,
  suiteId,
  initialSuiteRunId = '',
  onClearInitialSuiteRunId,
}: Options) {
  const queryClient = useQueryClient()
  const [historyOpen, setHistoryOpen] = useState(false)
  const [statusFilter, setStatusFilter] = useState<'all' | PerfRunStatus>('all')
  const [reportOpen, setReportOpen] = useState(Boolean(initialSuiteRunId))
  const [selectedSuiteRunId, setSelectedSuiteRunId] = useState(initialSuiteRunId)

  useEffect(() => {
    if (!initialSuiteRunId) return
    setSelectedSuiteRunId(initialSuiteRunId)
    setReportOpen(true)
  }, [initialSuiteRunId])

  const countQuery = useQuery({
    queryKey: ['perfSuiteRunsCount', projectId, suiteId],
    queryFn: () => api.listPerfSuiteRuns(projectId!, { suiteId, page: 1, pageSize: 1 }),
    enabled: Boolean(projectId && suiteId),
  })

  const historyQuery = useInfiniteQuery({
    queryKey: ['perfSuiteRunsHistory', projectId, suiteId, statusFilter],
    queryFn: ({ pageParam }) =>
      api.listPerfSuiteRuns(projectId!, {
        suiteId,
        status: statusFilter === 'all' ? undefined : statusFilter,
        page: pageParam,
        pageSize: HISTORY_PAGE_SIZE,
      }),
    initialPageParam: 1,
    getNextPageParam: (lastPage, allPages) => {
      const loaded = allPages.reduce((sum, page) => sum + listItems(page).length, 0)
      return loaded < listTotal(lastPage) ? allPages.length + 1 : undefined
    },
    enabled: Boolean(projectId && suiteId && historyOpen),
    refetchInterval: (query) => {
      const pages = query.state.data?.pages ?? []
      return pages.some((page) => listItems(page).some((item) => isPerfRunActive(item.status)))
        ? PERF_RUN_POLL_INTERVAL
        : false
    },
  })

  const reportQuery = useQuery({
    queryKey: ['perfSuiteRun', selectedSuiteRunId],
    queryFn: () => api.getPerfSuiteRun(selectedSuiteRunId),
    enabled: Boolean(selectedSuiteRunId && reportOpen),
    refetchInterval: (query) =>
      isPerfRunActive(query.state.data?.status) ? PERF_RUN_POLL_INTERVAL : false,
  })

  const stopMutation = useMutation({
    mutationFn: (suiteRunId: string) => api.stopPerfSuiteRun(suiteRunId),
    onSuccess: async (_result, suiteRunId) => {
      message.success('停止请求已发送，当前用例结束后将不再启动后续用例')
      await queryClient.invalidateQueries({ queryKey: ['perfSuiteRun', suiteRunId] })
      await queryClient.invalidateQueries({ queryKey: ['perfSuiteRunsHistory', projectId, suiteId] })
    },
    onError: (error) => message.error(getErrorMessage(error)),
  })

  const historyRuns = useMemo(
    () => (historyQuery.data?.pages ?? []).flatMap((page) => listItems(page)),
    [historyQuery.data],
  )
  const historyTotal = historyQuery.data?.pages?.[0] ? listTotal(historyQuery.data.pages[0]) : 0

  return {
    runCount: listTotal(countQuery.data),
    historyOpen,
    setHistoryOpen,
    statusFilter,
    setStatusFilter,
    historyQuery,
    historyRuns,
    historyTotal,
    reportOpen,
    selectedSuiteRunId,
    reportQuery,
    stopMutation,
    closeReport: () => {
      setReportOpen(false)
      if (initialSuiteRunId) onClearInitialSuiteRunId?.()
    },
    openReportFromHistory: (item: PerfSuiteRunSummary) => {
      setSelectedSuiteRunId(item.suiteRunId)
      setHistoryOpen(false)
      setReportOpen(true)
    },
    handleStarted: (run: PerfSuiteRun) => {
      queryClient.setQueryData(['perfSuiteRun', run.suiteRunId], run)
      void queryClient.invalidateQueries({ queryKey: ['perfSuiteRunsCount', projectId, suiteId] })
      void queryClient.invalidateQueries({ queryKey: ['perfSuiteRunsHistory', projectId, suiteId] })
      setSelectedSuiteRunId(run.suiteRunId)
      setReportOpen(true)
    },
  }
}
