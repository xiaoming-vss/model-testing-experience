import { useInfiniteQuery, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'

import { getRunEventFallbackInterval, getRunPollingInterval, RUN_HISTORY_POLL_INTERVAL } from '@/domain/runs/polling'
import { refreshRunQuery } from '@/domain/runs/refreshRunQuery'
import { isRunPollingStatus } from '@/domain/runs/status'
import { useRunEvents } from '@/domain/runs/useRunEvents'
import { useRunReportRefresh } from '@/domain/runs/useRunReportRefresh'
import { api, listItems, type UiTestSuiteRunSummary } from '@/services/api'
import { listTotal } from '@/shared/api/request'
import { message } from '@/shared/utils/feedback'
import { compareByOrderNo } from '@/shared/utils/order'
import { getUiSuiteReadiness } from '../utils/detailRunView'
import { getUiTestSuiteRunId } from '../utils/runHelpers'

const RUN_HISTORY_PAGE_SIZE = 20

function useSuiteRunQueries(
  suiteId: string, suiteRunHistoryOpen: boolean, suiteRunReportOpen: boolean,
  selectedSuiteRunId: string, activePollingSuiteRunId: string,
) {
  const queryClient = useQueryClient()
  const suiteEventsConnected = useRunEvents('ui-suite', activePollingSuiteRunId, Boolean(activePollingSuiteRunId), () => {
    void refreshRunQuery(queryClient, ['uiTestSuiteRun', activePollingSuiteRunId])
    void refreshRunQuery(queryClient, ['uiTestSuiteRunReport', activePollingSuiteRunId])
  })
  const reportStatus = queryClient.getQueryData<UiTestSuiteRunSummary>(['uiTestSuiteRunReport', selectedSuiteRunId])?.status
  const reportEventsConnected = useRunEvents('ui-suite', selectedSuiteRunId,
    suiteRunReportOpen && selectedSuiteRunId !== activePollingSuiteRunId && Boolean(selectedSuiteRunId) && getRunPollingInterval(reportStatus) !== false, () => {
      void refreshRunQuery(queryClient, ['uiTestSuiteRunReport', selectedSuiteRunId])
    })

  const suiteRunHistoryQuery = useInfiniteQuery({
    queryKey: ['uiTestSuiteRuns', suiteId],
    queryFn: ({ pageParam }) =>
      api.getUiTestSuiteRuns(suiteId, { page: pageParam, pageSize: RUN_HISTORY_PAGE_SIZE }),
    initialPageParam: 1,
    getNextPageParam: (lastPage, allPages) => {
      const loaded = allPages.reduce((sum, page) => sum + listItems(page).length, 0)
      return loaded < listTotal(lastPage) ? allPages.length + 1 : undefined
    },
    enabled: Boolean(suiteId),
    refetchOnWindowFocus: false,
    refetchInterval: suiteRunHistoryOpen ? RUN_HISTORY_POLL_INTERVAL : false,
  })
  const refetchSuiteHistory = suiteRunHistoryQuery.refetch
  useEffect(() => {
    if (suiteRunHistoryOpen) void refetchSuiteHistory({ cancelRefetch: false })
  }, [refetchSuiteHistory, suiteRunHistoryOpen])
  const activeSuiteRunQuery = useQuery({
    queryKey: ['uiTestSuiteRun', activePollingSuiteRunId],
    queryFn: ({ signal }) => api.getUiTestSuiteRun(activePollingSuiteRunId, signal),
    enabled: Boolean(activePollingSuiteRunId),
    refetchOnWindowFocus: false,
    refetchInterval: (query) => {
      const data = query.state.data as UiTestSuiteRunSummary | undefined
      return suiteEventsConnected ? false : getRunEventFallbackInterval(data?.status)
    },
  })
  // 画布即使在报告关闭时也需要用例和步骤的实时执行状态。
  const activeSuiteReportQuery = useQuery({
    queryKey: ['uiTestSuiteRunReport', activePollingSuiteRunId],
    queryFn: ({ signal }) => api.getUiTestSuiteRunReport(activePollingSuiteRunId, signal),
    enabled: Boolean(activePollingSuiteRunId),
    refetchOnWindowFocus: false,
    refetchInterval: (query) => suiteEventsConnected ? false : getRunEventFallbackInterval(query.state.data?.status),
  })
  const suiteRunReportQuery = useQuery({
    queryKey: ['uiTestSuiteRunReport', selectedSuiteRunId],
    queryFn: ({ signal }) => api.getUiTestSuiteRunReport(selectedSuiteRunId, signal),
    enabled: suiteRunReportOpen && Boolean(selectedSuiteRunId),
    refetchOnWindowFocus: false,
    // 用例级进度靠报告明细轮询：打开期间与运行摘要同节奏刷新，终态自动停止。
    refetchInterval: (query) => (reportEventsConnected || (selectedSuiteRunId === activePollingSuiteRunId && suiteEventsConnected))
      ? false : getRunEventFallbackInterval(query.state.data?.status),
  })

  const polledSuiteRunSummary = activeSuiteRunQuery.data?.suiteRunId === selectedSuiteRunId
    ? activeSuiteRunQuery.data
    : suiteRunHistoryQuery.data?.pages
        .flatMap((page) => listItems(page))
        .find((run) => run.suiteRunId === selectedSuiteRunId)
  useRunReportRefresh({
    queryKey: 'uiTestSuiteRunReport', runId: selectedSuiteRunId, open: suiteRunReportOpen,
    status: polledSuiteRunSummary?.status, reportStatus: suiteRunReportQuery.data?.status,
  })

  return {
    suiteRunHistoryQuery, refetchSuiteHistory, activeSuiteRunQuery, activeSuiteReportQuery,
    suiteRunReportQuery, polledSuiteRunSummary,
  }
}

export function useUiSuiteRuns(suiteId: string) {
  const queryClient = useQueryClient()
  const [searchParams, setSearchParams] = useSearchParams()
  const [suiteRunHistoryOpen, setSuiteRunHistoryOpen] = useState(false)
  const [suiteRunReportOpen, setSuiteRunReportOpen] = useState(false)
  const [selectedSuiteRunId, setSelectedSuiteRunId] = useState('')
  const [activePollingSuiteRunId, setActivePollingSuiteRunId] = useState('')
  const [loadingSuiteRunHistoryId, setLoadingSuiteRunHistoryId] = useState('')
  const [refreshingSuiteRunReport, setRefreshingSuiteRunReport] = useState(false)
  const [expandedSuiteRunItemIds, setExpandedSuiteRunItemIds] = useState<string[]>([])

  const {
    suiteRunHistoryQuery, refetchSuiteHistory, activeSuiteRunQuery, activeSuiteReportQuery,
    suiteRunReportQuery, polledSuiteRunSummary,
  } = useSuiteRunQueries(suiteId, suiteRunHistoryOpen, suiteRunReportOpen, selectedSuiteRunId, activePollingSuiteRunId)

  const suiteRunHistory = useMemo(
    () =>
      (suiteRunHistoryQuery.data?.pages.flatMap((page) => listItems(page)) ?? []).sort((left, right) => {
        const leftTime = new Date(left.startedAt || left.createdAt || left.updatedAt || '').getTime()
        const rightTime = new Date(right.startedAt || right.createdAt || right.updatedAt || '').getTime()
        return (Number.isNaN(rightTime) ? 0 : rightTime) - (Number.isNaN(leftTime) ? 0 : leftTime)
      }),
    [suiteRunHistoryQuery.data],
  )
  const suiteRunHistoryTotal = suiteRunHistoryQuery.data?.pages[0]
    ? listTotal(suiteRunHistoryQuery.data.pages[0])
    : 0
  const latestSuiteRun = useMemo(
    () =>
      (activeSuiteRunQuery.data?.suiteRunId === selectedSuiteRunId ? activeSuiteRunQuery.data : undefined) ??
      suiteRunHistory[0] ??
      null,
    [activeSuiteRunQuery.data, selectedSuiteRunId, suiteRunHistory],
  )
  const readiness = useMemo(() => getUiSuiteReadiness(latestSuiteRun), [latestSuiteRun])

  const selectedSuiteRunSummary = useMemo(
    () => polledSuiteRunSummary ?? null,
    [polledSuiteRunSummary],
  )
  const suiteRunReport = suiteRunReportQuery.data
    ? { ...suiteRunReportQuery.data, ...(isRunPollingStatus(suiteRunReportQuery.data.status) ? selectedSuiteRunSummary : undefined) }
    : null
  const orderedSuiteRunItems = useMemo(
    () =>
      [...(suiteRunReport?.items ?? [])].sort(
        (left, right) =>
          compareByOrderNo(left, right) ||
          (left.caseName ?? '').localeCompare(right.caseName ?? ''),
      ),
    [suiteRunReport?.items],
  )

  const runningSuiteItems = activeSuiteReportQuery.data?.status === 'running' && activeSuiteRunQuery.data?.status === 'running'
    ? activeSuiteReportQuery.data.items ?? [] : []

  useEffect(() => {
    setSuiteRunHistoryOpen(false)
    setSuiteRunReportOpen(false)
    setSelectedSuiteRunId('')
    setActivePollingSuiteRunId('')
    setLoadingSuiteRunHistoryId('')
    setRefreshingSuiteRunReport(false)
    setExpandedSuiteRunItemIds([])
  }, [suiteId])

  useEffect(() => {
    const nextSuiteRunId = searchParams.get('suiteRunId') ?? ''
    if (!nextSuiteRunId) return

    setSelectedSuiteRunId((current) => (current === nextSuiteRunId ? current : nextSuiteRunId))
    setActivePollingSuiteRunId(nextSuiteRunId)
    setSuiteRunReportOpen(true)
  }, [searchParams])

  useEffect(() => {
    const currentSuiteRun = activeSuiteRunQuery.data
    if (!currentSuiteRun?.suiteRunId) return

    if (!isRunPollingStatus(currentSuiteRun.status)) {
      setActivePollingSuiteRunId((current) => (current === currentSuiteRun.suiteRunId ? '' : current))
      queryClient.invalidateQueries({ queryKey: ['uiTestSuiteRuns', suiteId] })
    }
  }, [activeSuiteRunQuery.data, queryClient, suiteId])

  useEffect(() => {
    if (!selectedSuiteRunId) {
      if (loadingSuiteRunHistoryId) setLoadingSuiteRunHistoryId('')
      return
    }

    if (suiteRunReportQuery.isFetching) return
    if (loadingSuiteRunHistoryId === selectedSuiteRunId) {
      setLoadingSuiteRunHistoryId('')
    }
  }, [loadingSuiteRunHistoryId, selectedSuiteRunId, suiteRunReportQuery.isFetching])

  useEffect(() => {
    setExpandedSuiteRunItemIds([])
  }, [suiteRunReportQuery.data?.suiteRunId])

  function handleOpenSuiteRunHistoryItem(runSummary: UiTestSuiteRunSummary) {
    const suiteRunId = getUiTestSuiteRunId(runSummary)
    setLoadingSuiteRunHistoryId(suiteRunId)
    setSelectedSuiteRunId(suiteRunId)
    setSuiteRunReportOpen(true)
    setSuiteRunHistoryOpen(false)
    if (isRunPollingStatus(runSummary.status) && suiteRunId) {
      setActivePollingSuiteRunId(suiteRunId)
    }
    if (suiteRunId) {
      setSearchParams({ suiteRunId }, { replace: true })
    }
  }

  function closeSuiteRunReport() {
    setSuiteRunReportOpen(false)
    setSelectedSuiteRunId('')
    setLoadingSuiteRunHistoryId('')
    setSearchParams({}, { replace: true })
  }

  function toggleSuiteRunItem(itemKey: string) {
    setExpandedSuiteRunItemIds((current) => (current.includes(itemKey) ? current.filter((item) => item !== itemKey) : [...current, itemKey]))
  }

  async function handleRefreshSuiteRunReport() {
    if (!selectedSuiteRunId) return

    setRefreshingSuiteRunReport(true)
    try {
      await suiteRunReportQuery.refetch()
      await queryClient.invalidateQueries({ queryKey: ['uiTestSuiteRun', selectedSuiteRunId] })
      await queryClient.invalidateQueries({ queryKey: ['uiTestSuiteRuns', suiteId] })
      message.success('报告已刷新')
    } finally {
      setRefreshingSuiteRunReport(false)
    }
  }

  function openCreatedRun(suiteRunId: string) {
    queryClient.invalidateQueries({ queryKey: ['uiTestSuiteRuns', suiteId] })
    void refetchSuiteHistory()
    setSelectedSuiteRunId(suiteRunId)
    setActivePollingSuiteRunId(suiteRunId)
    setSuiteRunReportOpen(true)
    setSuiteRunHistoryOpen(false)
    setLoadingSuiteRunHistoryId('')
    setSearchParams({ suiteRunId }, { replace: true })
  }

  return {
    openCreatedRun,
    runningSuiteItems,
    latestSuiteRun,
    view: {
      suiteRunHistoryOpen, setSuiteRunHistoryOpen, suiteRunHistoryQuery, suiteRunHistory,
      suiteRunHistoryTotal, loadingSuiteRunHistoryId, handleOpenSuiteRunHistoryItem,
      suiteRunReportOpen, closeSuiteRunReport, suiteRunReportQuery, suiteRunReport,
      handleRefreshSuiteRunReport, refreshingSuiteRunReport, selectedSuiteRunId,
      orderedSuiteRunItems, selectedSuiteRunSummary, expandedSuiteRunItemIds,
      toggleSuiteRunItem, readiness,
    },
  }
}
