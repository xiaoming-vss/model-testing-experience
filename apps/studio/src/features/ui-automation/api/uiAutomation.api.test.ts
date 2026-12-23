import { afterEach, expect, it, vi } from 'vitest'
import { uiAutomationApi as api } from './uiAutomation.api'

afterEach(() => vi.unstubAllGlobals())

function captureRequests(data: object = {}) {
  const fetch = vi.fn<(url: string, init: RequestInit) => Promise<Response>>(async () => Response.json({ code: 0, data }))
  vi.stubGlobal('fetch', fetch)
  return fetch
}

it('按仓库、模块、需求及绑定状态查询有效 UI 用例，并支持空模块筛选', async () => {
  const fetch = captureRequests({ items: [], total: 0 })
  await api.listProjectUiCases('p', { softwareRepositoryId: 'repo', module: 'login', requirementId: 'req', bindingStatus: 'needs_review', invalidated: false, page: 2, pageSize: 20 })
  expect(fetch.mock.calls[0][0]).toBe('/v1/projects/p/ui-test-cases?softwareRepositoryId=repo&module=login&requirementId=req&bindingStatus=needs_review&invalidated=false&page=2&pageSize=20')
  await api.listProjectUiCases('p', { module: '', page: 1, pageSize: 20 })
  expect(fetch.mock.calls[1][0]).toBe('/v1/projects/p/ui-test-cases?page=1&pageSize=20&module=')
})

it('清空来源传 null，独立调试不传测试集 ID', async () => {
  const fetch = captureRequests()
  await api.updateUiCase('c', { requirementId: null })
  await api.debugRunUiCase('c', { environmentId: 'env' })
  await api.reviewUiCaseFunctionLink('c', 'link')
  expect(fetch.mock.calls.map(([url, init]) => [url, init.method, init.body])).toEqual([
    ['/v1/ui-test-cases/c', 'PATCH', '{"requirementId":null}'],
    ['/v1/ui-test-cases/c/debug-run', 'POST', '{"environmentId":"env"}'],
    ['/v1/ui-test-cases/c/function-links/link/review', 'POST', undefined],
  ])
})

it('批量引用保留新增和跳过计数，排序按条目 ID 提交', async () => {
  const result = { addedCount: 1, skippedCount: 1, items: [] }
  const fetch = captureRequests(result)
  expect(await api.addUiSuiteItems('s', ['a', 'b'])).toEqual(result)
  await api.reorderUiSuiteItems('s', ['2', '1'])
  await api.deleteUiSuiteItem('s', '2')
  expect(fetch.mock.calls.map(([url, init]) => [url, init.method, init.body])).toEqual([
    ['/v1/ui-test-suites/s/items', 'POST', '{"caseIds":["a","b"]}'],
    ['/v1/ui-test-suites/s/items/order', 'PUT', '{"itemIds":["2","1"]}'],
    ['/v1/ui-test-suites/s/items/2', 'DELETE', undefined],
  ])
})
