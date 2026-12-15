import { useMemo, useState } from 'react'
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { PERF_RUN_POLL_INTERVAL } from '@/domain/runs/polling'
import { api, listItems, listTotal } from '@/services/api'
import { message } from '@/shared/utils/feedback'
import { getErrorMessage } from '@/utils/format'
import type { PerfRun, PerfRunStatus, PerfRunSummary } from '../types'
import { isPerfRunActive } from '../utils/perf'
import type { PerfCaseRunTab } from '../components/PerfCaseRunDetailContent'

const HISTORY_PAGE_SIZE = 10
const DEFAULT_CONSOLE_HEIGHT = 280
const MIN_CONSOLE_HEIGHT = 170
const MAX_CONSOLE_HEIGHT = 520

type Options = {
  projectId?: string
  activeCaseId: string
  onSelectCase?: (caseId: string) => void
}

function useConsoleResize() {
  const [height, setHeight] = useState(DEFAULT_CONSOLE_HEIGHT)
  const [resizing, setResizing] = useState(false)

  function onPointerDown(event: React.PointerEvent<HTMLDivElement>) {
    event.preventDefault()
    setResizing(true)
    const startY = event.clientY
    const startHeight = height

    function onMove(moveEvent: PointerEvent) {
      const next = Math.max(
        MIN_CONSOLE_HEIGHT,
        Math.min(MAX_CONSOLE_HEIGHT, startHeight + (startY - moveEvent.clientY)),
      )
      setHeight(next)
    }

    function onUp() {
      setResizing(false)
      window.removeEventListener('pointermove', onMove)
      window.removeEventListener('pointerup', onUp)
    }

    window.addEventListener('pointermove', onMove)
    window.addEventListener('pointerup', onUp)
  }

  return { height, resizing, onPointerDown }
}

export function usePerfCaseRuns({ projectId, activeCaseId, onSelectCase }: Options) {
  const queryClient = useQueryClient()
  const [historyOpen, setHistoryOpen] = useState(false)
  const [historyCaseId, setHistoryCaseId] = useState('')
  const [historyStatus, setHistoryStatus] = useState<'all' | PerfRunStatus>('all')
  const [selectedRunIdByCase, setSelectedRunIdByCase] = useState<Record<string, string>>({})
  const [consoleOpen, setConsoleOpen] = useState(true)
  const [consoleTab, setConsoleTab] = useState<PerfCaseRunTab>('overview')
  const resize = useConsoleResize()

  const latestQuery = useQuery({
    queryKey: ['perfCaseLatestRun', projectId, activeCaseId],
    queryFn: () =>
      api.listPerfRuns(projectId!, {
        caseId: activeCaseId,
        triggerType: 'manual',
        page: 1,
        pageSize: 1,
      }),
    enabled: Boolean(projectId && activeCaseId),
  })

  const latestRunId = listItems(latestQuery.data)[0]?.runId ?? ''
  const activeHistoryTotal = listTotal(latestQuery.data)
  const consoleRunId = activeCaseId ? selectedRunIdByCase[activeCaseId] || latestRunId : ''
  const isViewingHistory = Boolean(consoleRunId && latestRunId && consoleRunId !== latestRunId)

  const consoleRunQuery = useQuery({
    queryKey: ['perfRun', consoleRunId],
    queryFn: () => api.getPerfRun(consoleRunId),
    enabled: Boolean(consoleRunId && consoleOpen),
    refetchInterval: (query) =>
      isPerfRunActive(query.state.data?.status) ? PERF_RUN_POLL_INTERVAL : false,
  })

  const historyQuery = useInfiniteQuery({
    queryKey: ['perfCaseRunsHistory', projectId, historyCaseId, historyStatus],
    queryFn: ({ pageParam }) =>
      api.listPerfRuns(projectId!, {
        caseId: historyCaseId,
        triggerType: 'manual',
        status: historyStatus === 'all' ? undefined : historyStatus,
        page: pageParam,
        pageSize: HISTORY_PAGE_SIZE,
      }),
    initialPageParam: 1,
    getNextPageParam: (lastPage, allPages) => {
      const loaded = allPages.reduce((sum, page) => sum + listItems(page).length, 0)
      return loaded < listTotal(lastPage) ? allPages.length + 1 : undefined
    },
    enabled: Boolean(projectId && historyCaseId && historyOpen),
    refetchInterval: (query) => {
      const pages = query.state.data?.pages ?? []
      return pages.some((page) => listItems(page).some((item) => isPerfRunActive(item.status)))
        ? PERF_RUN_POLL_INTERVAL
        : false
    },
  })

  const stopMutation = useMutation({
    mutationFn: (runId: string) => api.stopPerfRun(runId),
    onSuccess: async (_result, runId) => {
      message.success('停止请求已发送')
      await queryClient.invalidateQueries({ queryKey: ['perfRun', runId] })
      await queryClient.invalidateQueries({ queryKey: ['perfCaseLatestRun', projectId] })
      await queryClient.invalidateQueries({ queryKey: ['perfCaseRunsHistory', projectId] })
    },
    onError: (error) => message.error(getErrorMessage(error)),
  })

  const historyRuns = useMemo(
    () => (historyQuery.data?.pages ?? []).flatMap((page) => listItems(page)),
    [historyQuery.data],
  )
  const historyTotal = historyQuery.data?.pages?.[0] ? listTotal(historyQuery.data.pages[0]) : 0

  return {
    historyOpen,
    setHistoryOpen,
    historyCaseId,
    historyStatus,
    setHistoryStatus,
    historyQuery,
    historyRuns,
    historyTotal,
    activeHistoryTotal,
    consoleRunId,
    isViewingHistory,
    consoleRunQuery,
    consoleOpen,
    setConsoleOpen,
    consoleTab,
    setConsoleTab,
    consoleHeight: resize.height,
    isResizingConsole: resize.resizing,
    handleSplitterPointerDown: resize.onPointerDown,
    stopMutation,
    openHistory: (caseId: string) => {
      setHistoryCaseId(caseId)
      setHistoryStatus('all')
      setHistoryOpen(true)
    },
    selectForConsole: (item: PerfRunSummary) => {
      if (item.caseId && item.caseId !== activeCaseId) onSelectCase?.(item.caseId)
      setSelectedRunIdByCase((current) => ({ ...current, [item.caseId]: item.runId }))
      setHistoryOpen(false)
      setConsoleOpen(true)
      setConsoleTab('overview')
    },
    backToLatest: () => {
      if (!activeCaseId) return
      setSelectedRunIdByCase((current) => {
        const next = { ...current }
        delete next[activeCaseId]
        return next
      })
    },
    handleStarted: (run: PerfRun) => {
      queryClient.setQueryData(['perfRun', run.runId], run)
      void queryClient.invalidateQueries({ queryKey: ['perfCaseLatestRun', projectId, run.caseId] })
      void queryClient.invalidateQueries({ queryKey: ['perfCaseRunsHistory', projectId, run.caseId] })
      setSelectedRunIdByCase((current) => ({ ...current, [run.caseId]: run.runId }))
      setConsoleOpen(true)
      setConsoleTab('overview')
    },
  }
}
