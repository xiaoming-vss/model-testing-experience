import { afterEach, expect, it, vi } from 'vitest'
import { performanceApi } from './performance.api'

afterEach(() => {
  vi.restoreAllMocks()
})

it('创建和读取性能套件运行时保留对象结构及迭代信息', async () => {
  const data = {
    suiteRunId: 'run-1',
    sprintId: 'sprint-1',
    status: 'running',
    items: [{ itemId: 'item-1', status: 'queued' }],
  }
  vi.spyOn(globalThis, 'fetch').mockImplementation(async () =>
    new Response(JSON.stringify({ code: 0, message: 'ok', data })),
  )
  const started = await performanceApi.startPerfSuiteRun('suite-1', {
    sprintId: 'sprint-1',
    environmentId: 'env-1',
    monitoringConnectionId: 'monitor-1',
  })
  expect(started).toStrictEqual(data)
  expect(await performanceApi.getPerfSuiteRun(started.suiteRunId)).toStrictEqual(data)
})
