import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { PaneActiveContext } from '@/shared/ui/paneActivity'
import { generationCandidatesApi } from '../api/generationCandidates.api'
import { ApiMatchExtractionWorkspace } from './ApiMatchExtractionWorkspace'

vi.mock('./CandidateStageWorkspace', () => ({
  CandidateStageWorkspace: ({ initialCandidateId }: { initialCandidateId: string }) => <div>提取候选 {initialCandidateId}</div>,
}))

const url = '/v1/requirements/req/generation/api/stages/interface_extract/attempts/extract-1'
const target = { attemptId: 'extract-1', confirmationId: 'confirmation-1' }
const queued = { ...target, status: 'pending', candidateId: null, errorMessage: '' }
const reply = (data: unknown, status = 200) => Response.json({ code: status === 200 ? 0 : status, data }, { status })
const fetcher = vi.fn<typeof fetch>()
const clients: QueryClient[] = []
function mount() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  clients.push(client)
  const view = (active: boolean) => <QueryClientProvider client={client}><PaneActiveContext.Provider value={active}>
    <ApiMatchExtractionWorkspace requirementId="req" projectId="project" target={target} open
      onClose={() => {}} chooseConnection={async () => ({ connectionId: 'llm', instruction: '' })} />
  </PaneActiveContext.Provider></QueryClientProvider>
  const result = render(view(true))
  return { setActive: (active: boolean) => result.rerender(view(active)) }
}
beforeEach(() => {
  fetcher.mockReset()
  vi.stubGlobal('fetch', fetcher)
})
afterEach(() => {
  cleanup()
  clients.splice(0).forEach(client => client.clear())
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  vi.useRealTimers()
})

it('按尝试定位指定候选，当前已采用或候选分页不参与定位', async () => {
  fetcher.mockImplementation(async request => {
    expect(request).toBe(url)
    return reply({ ...queued, candidateId: 'exact-candidate', status: 'success' })
  })
  const current = vi.spyOn(generationCandidatesApi, 'current')
  const list = vi.spyOn(generationCandidatesApi, 'list')
  const detail = vi.spyOn(generationCandidatesApi, 'detail').mockResolvedValue({
    candidateId: 'exact-candidate', currentAttemptId: target.attemptId, apiMatchContext: { confirmationId: target.confirmationId },
  } as never)
  mount()
  expect(await screen.findByText('提取候选 exact-candidate')).toBeVisible()
  expect(detail).toHaveBeenCalledWith('req', 'api', 'interface_extract', 'exact-candidate')
  expect(current).not.toHaveBeenCalled()
  expect(list).not.toHaveBeenCalled()
})

it('旧接口下扫描第二页，且未核对之前不展示其他已采用结果', async () => {
  fetcher.mockResolvedValue(reply(null, 404))
  const list = vi.spyOn(generationCandidatesApi, 'list')
    .mockResolvedValueOnce({ items: [{ candidateId: 'other-adopted', currentAttemptId: 'other-attempt' } as never], total: 21, page: 1, pageSize: 20 })
    .mockResolvedValueOnce({ items: [{ candidateId: 'second-page', currentAttemptId: target.attemptId } as never], total: 21, page: 2, pageSize: 20 })
  const detail = vi.spyOn(generationCandidatesApi, 'detail').mockResolvedValue({
    candidateId: 'second-page', currentAttemptId: target.attemptId, apiMatchContext: { confirmationId: target.confirmationId },
  } as never)
  mount()
  expect(await screen.findByText('提取候选 second-page')).toBeVisible()
  expect(list.mock.calls.map(call => call[3])).toEqual([1, 2])
  expect(detail).toHaveBeenCalledTimes(1)
})

it.each([
  [{ ...queued, status: 'failed', errorMessage: '提取执行失败' }, 200, '本次配置提取未完成'],
  [queued, 200, '本次配置提取正在排队'],
  [{ ...queued, status: 'success' }, 200, '此次提取的候选暂不可用'],
  [{ ...queued, confirmationId: 'another-confirmation' }, 200, '无法读取此次配置提取'],
  [null, 403, '无法读取此次配置提取'],
])('排队、失败、缺少候选及授权错误保持在本次尝试', async (data, status, message) => {
  fetcher.mockResolvedValue(reply(data, status))
  const detail = vi.spyOn(generationCandidatesApi, 'detail')
  mount()
  expect(await screen.findByText(message)).toBeVisible()
  expect(detail).not.toHaveBeenCalled()
  expect(screen.getByText('提取尝试 extract-1')).toBeVisible()
})

it('切到其他工作面板时暂停排队轮询，切回后恢复读取', async () => {
  vi.useFakeTimers()
  fetcher.mockImplementation(async () => reply(queued))
  const { setActive } = mount()
  await act(async () => { await vi.advanceTimersByTimeAsync(10) })
  expect(screen.getByText('本次配置提取正在排队')).toBeInTheDocument()
  const initialReadCount = fetcher.mock.calls.length
  setActive(false)
  await act(async () => { await vi.advanceTimersByTimeAsync(10_000) })
  expect(fetcher).toHaveBeenCalledTimes(initialReadCount)
  setActive(true)
  await act(async () => { await vi.advanceTimersByTimeAsync(10_000) })
  expect(fetcher.mock.calls.length).toBeGreaterThan(initialReadCount)
})
