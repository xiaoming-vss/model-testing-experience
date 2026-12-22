import { useMutation, useQuery } from '@tanstack/react-query'
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'

import { getRunEventFallbackInterval, getRunPollingInterval } from '@/domain/runs/polling'
import { refreshRunQuery } from '@/domain/runs/refreshRunQuery'
import { isRunPollingStatus } from '@/domain/runs/status'
import { DebugStreamUnavailable, startDebugStream } from '@/domain/runs/startDebugStream'
import { useRunEvents } from '@/domain/runs/useRunEvents'
import { api, ApiError, type UiTestCase, type UiTestCaseRun } from '@/services/api'
import { type ListResponse } from '@/shared/api/request'
import { isCaseInvalidated } from '@/shared/utils/caseInvalidation'
import { message } from '@/shared/utils/feedback'
import { normalizeUiTestCaseId } from '@/utils/format'
import { getUiTestCaseRunId } from '../utils/runHelpers'
import type { UiCaseSuite } from './useUiCaseSuite'

export function useUiCaseDebug(
  suite: UiCaseSuite,
  activeCaseId: string,
  handleRunError: (error: Error) => void,
) {
  const { suiteId, queryClient, resolvedEnvironmentId } = suite
  const [selectedRunId, setSelectedRunId] = useState('')
  const [liveUiRunId, setLiveUiRunId] = useState('')
  const debugStreamRef = useRef<{ abort: () => void } | null>(null)

  // Invalidate even A → B → A requests, including streams still waiting for their first event.
  const currentRequest = useRef<symbol | null>(null)
  useLayoutEffect(() => {
    setSelectedRunId('')
    setLiveUiRunId('')
    return () => {
      currentRequest.current = null
      debugStreamRef.current?.abort()
      debugStreamRef.current = null
    }
  }, [activeCaseId, suiteId])

  const caseStatus = queryClient.getQueryData<UiTestCaseRun>(['uiTestCaseRun', selectedRunId])?.status
  const caseEventsConnected = useRunEvents('ui-case', selectedRunId, Boolean(selectedRunId) && selectedRunId !== liveUiRunId && getRunPollingInterval(caseStatus) !== false, () => {
    void refreshRunQuery(queryClient, ['uiTestCaseRun', selectedRunId])
  })
  const uiTestCaseRunQuery = useQuery({
    queryKey: ['uiTestCaseRun', selectedRunId],
    queryFn: ({ signal }) => api.getUiTestCaseRun(selectedRunId, signal),
    enabled: Boolean(selectedRunId),
    refetchOnWindowFocus: false,
    refetchInterval: (query) => {
      const data = query.state.data as UiTestCaseRun | undefined
      return (caseEventsConnected || selectedRunId === liveUiRunId) ? false : getRunEventFallbackInterval(data?.status)
    },
  })
  useEffect(() => {
    const error = uiTestCaseRunQuery.error
    if (!selectedRunId || selectedRunId === liveUiRunId || !(error instanceof ApiError) || error.status !== 404) return
    const current = queryClient.getQueryData<UiTestCaseRun>(['uiTestCaseRun', selectedRunId])
    if (current?.status && getRunPollingInterval(current.status) === false) return
    queryClient.setQueryData<UiTestCaseRun>(['uiTestCaseRun', selectedRunId], current => ({
      ...current,
      runId: selectedRunId,
      status: 'error',
      success: false,
      errorMessage: '调试结果已清理，无法找回，请重新运行',
    }))
  }, [selectedRunId, liveUiRunId, queryClient, uiTestCaseRunQuery.error])

  const debugRunMutation = useMutation({
    mutationKey: ['debugUiCase', suiteId, activeCaseId],
    mutationFn: async (request: symbol) => {
      if (request !== currentRequest.current) throw new Error('已切换用例')
      const latestCase = queryClient.getQueryData<ListResponse<UiTestCase>>(['uiTestCases', suiteId])
        ?.find(item => normalizeUiTestCaseId(item) === activeCaseId)
      if (!latestCase || isCaseInvalidated(latestCase)) {
        throw new Error('未选择可运行的 UI测试用例')
      }
      if (!resolvedEnvironmentId) {
        throw new Error('请先选择 UI 环境')
      }

      const body = { environmentId: resolvedEnvironmentId }
      let runId = ''
      try {
        const stream = await startDebugStream<UiTestCaseRun>('ui-case', activeCaseId, body, (event) => {
          if (request !== currentRequest.current) return
          if (event.type === 'changed') {
            void queryClient.invalidateQueries({ queryKey: ['uiTestCaseRun', runId] })
          } else if (event.type === 'execution_finished') {
            const { status } = event.data as Pick<UiTestCaseRun, 'status'>
            void queryClient.cancelQueries({ queryKey: ['uiTestCaseRun', runId], exact: true })
            queryClient.setQueryData<UiTestCaseRun>(['uiTestCaseRun', runId], current => ({
              ...current,
              runId,
              status,
              success: status === 'success',
            }))
          } else if (event.type === 'finished') {
            const result = event.data as UiTestCaseRun
            // A request begun before this event must not replace the final result.
            void queryClient.cancelQueries({ queryKey: ['uiTestCaseRun', runId], exact: true })
            queryClient.setQueryData(['uiTestCaseRun', runId], result)
            setLiveUiRunId('')
            if (result.status === 'success') message.success('调试运行完成')
            else if (result.status === 'canceled') message.info('调试运行已停止')
            else message.error(result.errorMessage || '调试运行完成，存在失败项')
          } else if (event.type === 'disconnected') {
            setLiveUiRunId('')
            message.warning('实时连接已断开，结果可能无法找回')
          }
        })
        runId = getUiTestCaseRunId(stream.initial)
        return { runRecord: stream.initial, stream }
      } catch (error) {
        if (request !== currentRequest.current || !(error instanceof DebugStreamUnavailable)) throw error
        message.warning('实时连接不可用，结果可能无法找回')
        return { runRecord: await api.debugRunUiTestCase(activeCaseId, { ...body, liveDebug: true }), stream: null }
      }
    },
    onError: (error, request) => {
      if (request === currentRequest.current) handleRunError(error)
    },
    onSuccess: ({ runRecord, stream }, request) => {
      if (request !== currentRequest.current) return stream?.abort()
      debugStreamRef.current?.abort()
      debugStreamRef.current = stream
      const runId = getUiTestCaseRunId(runRecord)
      if (!runId) {
        stream?.abort()
        message.error('未获取到运行记录 ID')
        return
      }

      queryClient.setQueryData(['uiTestCaseRun', runId], runRecord)
      setSelectedRunId(runId)
      setLiveUiRunId(stream ? runId : '')
      message.success(isRunPollingStatus(runRecord.status) ? '已开始调试运行' : '调试运行记录已创建')
      stream?.activate()
    },
  })
  const currentRun = uiTestCaseRunQuery.data ?? null
  // 步骤卡片上的 PASS / FAIL 徽标取自最近一次调试运行，按顺序号对齐当前用例的步骤。
  const currentRunStepResults = useMemo(
    () => [...(currentRun?.stepResults ?? [])],
    [currentRun?.stepResults],
  )
  async function handleRefreshUiRunDetail() {
    if (!selectedRunId) return
    await uiTestCaseRunQuery.refetch()
  }

  function startDebug() {
    const request = Symbol(activeCaseId)
    currentRequest.current = request
    debugRunMutation.mutate(request)
  }

  return {
    selectedRunId, setSelectedRunId, liveUiRunId, setLiveUiRunId, debugStreamRef, caseStatus,
    caseEventsConnected, uiTestCaseRunQuery, currentRun, currentRunStepResults, debugRunMutation,
    startDebug, handleRefreshUiRunDetail,
  }
}

export type UiCaseDebug = ReturnType<typeof useUiCaseDebug>
