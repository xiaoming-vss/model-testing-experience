import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { message } from '@/shared/utils/feedback'
import * as auth from '@/features/auth/api/auth.api'
import { api } from '@/services/api'
import { zentaoMcpApi } from '@/features/base-services/api/zentaoMcp.api'
import { deferred } from '@/test/deferred'
import { readFollowUp, saveFollowUp } from '../utils/zentaoFollowUp'
import { bugsApi } from '../api/bugs.api'
import type { BugZentaoJob, BugZentaoPush } from '../types'
import { BugZentaoPushPanel } from './BugZentaoPushPanel'

vi.mock('@/shared/utils/feedback', () => ({ message: {
  success: vi.fn(), error: vi.fn(), info: vi.fn(), warning: vi.fn(),
} }))
const clients: QueryClient[] = []
const ready: BugZentaoPush = {
  executionMode: 'worker', status: 'not_pushed', ready: true, reason: '', remoteBugId: null,
  target: { project: 10, execution: 20, story: 30 }, errorMessage: '', actorUserId: 'owner',
  updatedAt: null, warnings: [],
}
const queued: BugZentaoJob = {
  jobId: 'j1', jobStatus: 'queued', taskType: 'zentao_bug_sync', protocolVersion: 1,
  result: { steps: {} },
}
const list = <T,>(items: T[]) => Object.assign([...items], { items: [...items], total: items.length })
beforeEach(() => {
  sessionStorage.clear()
  vi.spyOn(auth, 'getAuthenticatedUserId').mockReturnValue('current-owner')
  vi.spyOn(api, 'getProjectBindings').mockResolvedValue(list([{ provider: 'zentao', bindingId: 'b1', status: 'active', remoteResourceId: '10', mcpServiceId: 'mcp1' }]) as never)
  vi.spyOn(zentaoMcpApi, 'resources').mockImplementation(async (_projectId, kind) => list(kind === 'executions'
    ? [{ id: '20', name: '迭代一' }]
    : [{ id: '30', name: '需求一' }]) as never)
  vi.spyOn(bugsApi, 'getBugZentaoPushOptions').mockResolvedValue({
    target: ready.target, builds: [{ id: 'trunk', name: '主干' }],
    users: [{ account: 'dev', name: '开发甲' }],
    current: { remoteBugId: 50, openedBuild: ['999'], assignedTo: '' },
  })
})

it.each(['current-owner', 'other-member'])('restores a confirmed follow-up only for its original actor: %s', async (actor) => {
  saveFollowUp('current-owner', 'b1', { actor: 'current-owner', jobId: 'fields', requestId: 'same-request', started: false })
  vi.mocked(auth.getAuthenticatedUserId).mockReturnValue(actor)
  vi.spyOn(bugsApi, 'getBugZentaoPush').mockResolvedValue({ ...ready, status: 'succeeded', remoteBugId: 50,
    latestJob: { ...queued, jobId: 'fields', taskType: 'zentao_bug_fields_update', jobStatus: 'succeeded' } })
  const sync = vi.spyOn(bugsApi, 'submitBugZentaoSync').mockResolvedValue(queued)
  mount()
  if (actor === 'current-owner') await waitFor(() => expect(sync).toHaveBeenCalledExactlyOnceWith('b1', { requestId: 'same-request' }))
  else {
    expect(await screen.findByText('版本和指派人修改：已完成')).toBeInTheDocument()
    expect(sync).not.toHaveBeenCalled()
  }
})
afterEach(() => {
  cleanup(); clients.forEach((client) => client.clear()); clients.length = 0
  vi.restoreAllMocks(); vi.clearAllMocks()
})
function mount(canWrite = true) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  clients.push(client)
  render(<QueryClientProvider client={client}><BugZentaoPushPanel bugId="b1" projectId="project" canWrite={canWrite} /></QueryClientProvider>)
  return client
}

it('shows restored jobs as quarantined and prevents remote submission', async () => {
  vi.spyOn(bugsApi, 'getBugZentaoPush').mockResolvedValue({
    ...ready, ready: false, reason: '恢复环境的外部集成尚未核对，已暂停所有远端写入',
    latestJob: { ...queued, jobStatus: 'quarantined' },
  })
  const submit = vi.spyOn(bugsApi, 'submitBugZentaoSync')
  mount()
  expect(await screen.findByText('禅道同步：恢复隔离，等待外部核对')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: '推送到禅道' })).toBeDisabled()
  expect(submit).not.toHaveBeenCalled()
})

it('accepts a job without reporting remote success or using the old write endpoint', async () => {
  vi.spyOn(bugsApi, 'getBugZentaoPush').mockResolvedValue(ready)
  expect('pushBugToZentao' in bugsApi).toBe(false)
  const submit = vi.spyOn(bugsApi, 'submitBugZentaoSync').mockImplementation(async () => {
    vi.mocked(bugsApi.getBugZentaoPush).mockResolvedValue({ ...ready, ready: false, activeJob: queued, latestJob: queued })
    return queued
  })
  mount()
  await userEvent.click(await screen.findByRole('button', { name: '推送到禅道' }))
  await waitFor(() => expect(screen.getByRole('button', { name: '确认推送' })).toBeEnabled())
  await userEvent.click(screen.getByRole('button', { name: '确认推送' }))
  expect(await screen.findByText('禅道同步：已提交，等待执行')).toBeInTheDocument()
  expect(submit).toHaveBeenCalledExactlyOnceWith('b1', {
    requestId: expect.any(String), openedBuild: ['trunk'], assignedTo: '',
    executionId: 20, storyId: 30, expectedTarget: ready.target,
  })
  expect(message.info).toHaveBeenCalledWith('已提交，执行结果将自动更新')
  expect(message.success).not.toHaveBeenCalled()
  expect(screen.getByRole('button', { name: '推送到禅道' })).toBeDisabled()
})

it('reuses the request identifier after an uncertain submission response', async () => {
  vi.spyOn(bugsApi, 'getBugZentaoPush').mockResolvedValue(ready)
  const submit = vi.spyOn(bugsApi, 'submitBugZentaoSync')
    .mockRejectedValueOnce(new Error('连接中断'))
    .mockResolvedValue(queued)
  mount()
  await userEvent.click(await screen.findByRole('button', { name: '推送到禅道' }))
  await waitFor(() => expect(screen.getByRole('button', { name: '确认推送' })).toBeEnabled())
  await userEvent.click(screen.getByRole('button', { name: '确认推送' }))
  await waitFor(() => expect(message.error).toHaveBeenCalledWith('连接中断'))
  await waitFor(() => expect(screen.getByRole('button', { name: '确认推送' })).toBeEnabled())
  await userEvent.click(screen.getByRole('button', { name: '确认推送' }))
  await waitFor(() => expect(submit).toHaveBeenCalledTimes(2))
  expect(submit.mock.calls[0]).toEqual(submit.mock.calls[1])
})

it('resumes queued polling after reopening and refreshes history on a partial terminal result', async () => {
  vi.spyOn(bugsApi, 'getBugZentaoPush').mockResolvedValue({ ...ready, ready: false, activeJob: queued, latestJob: queued })
  const submit = vi.spyOn(bugsApi, 'submitBugZentaoSync')
  const client = mount(false)
  const refresh = vi.spyOn(client, 'invalidateQueries')
  expect(await screen.findByText('禅道同步：已提交，等待执行')).toBeInTheDocument()
  const partial: BugZentaoJob = { ...queued, jobStatus: 'partial', result: {
    steps: { create_bug: 'succeeded', 'upload_attachment:f1': 'failed', update_description: 'blocked' },
  } }
  vi.mocked(bugsApi.getBugZentaoPush).mockResolvedValue({ ...ready, status: 'succeeded', remoteBugId: 50,
    attachmentStatus: 'failed', latestJob: partial, activeJob: null })
  await waitFor(() => expect(screen.getByText('禅道同步：部分完成')).toBeInTheDocument(), { timeout: 4500 })
  expect(refresh).toHaveBeenCalledWith({ queryKey: ['bugActivities', 'b1'] })
  expect(message.warning).toHaveBeenCalledWith('禅道同步：部分完成')
  expect(message.success).not.toHaveBeenCalled()
  expect(submit).not.toHaveBeenCalled()
}, 10000)

it.each(['succeeded', 'unknown'] as const)('continues the confirmed content sync only after fields are %s', async (status) => {
  const existing: BugZentaoPush = { ...ready, status: 'succeeded', remoteBugId: 50, attachmentStatus: 'failed' }
  const fieldJob: BugZentaoJob = { ...queued, jobId: 'fields', taskType: 'zentao_bug_fields_update' }
  vi.spyOn(bugsApi, 'getBugZentaoPush').mockResolvedValue(existing)
  const fields = vi.spyOn(bugsApi, 'submitBugZentaoFields').mockImplementation(async () => {
    vi.mocked(bugsApi.getBugZentaoPush).mockResolvedValue({ ...existing, ready: false, activeJob: fieldJob, latestJob: fieldJob })
    return fieldJob
  })
  const sync = vi.spyOn(bugsApi, 'submitBugZentaoSync').mockResolvedValue(queued)
  const client = mount()
  await userEvent.click(await screen.findByRole('button', { name: '重试推送到禅道' }))
  await waitFor(() => expect(screen.getByRole('button', { name: '确认推送' })).toBeEnabled())
  await userEvent.click(screen.getByRole('combobox', { name: '禅道指派人' }).closest('.ant-select')!)
  await userEvent.click(await screen.findByText('开发甲 (dev)'))
  await userEvent.click(screen.getByRole('button', { name: '确认推送' }))
  await waitFor(() => expect(fields).toHaveBeenCalledOnce())
  expect(fields.mock.calls[0][1]).toMatchObject({ openedBuild: ['999'], assignedTo: 'dev' })
  expect(sync).not.toHaveBeenCalled()
  vi.mocked(bugsApi.getBugZentaoPush).mockResolvedValue({ ...existing, activeJob: null,
    latestJob: { ...fieldJob, jobStatus: status } })
  await client.invalidateQueries({ queryKey: ['bugZentaoPush', 'b1'] })
  if (status === 'succeeded') await waitFor(() => expect(sync).toHaveBeenCalledOnce())
  else {
    expect(await screen.findByText('版本和指派人修改：结果待核对')).toBeInTheDocument()
    expect(sync).not.toHaveBeenCalled()
  }
})

it('offers an explicit follow-up retry with the original requestId after continuation sync fails once', async () => {
  const existing: BugZentaoPush = { ...ready, status: 'succeeded', remoteBugId: 50, attachmentStatus: 'failed' }
  const fieldJob: BugZentaoJob = { ...queued, jobId: 'fields', taskType: 'zentao_bug_fields_update' }
  const succeededFieldJob: BugZentaoJob = { ...fieldJob, jobStatus: 'succeeded' }
  vi.spyOn(bugsApi, 'getBugZentaoPush').mockResolvedValue(existing)
  vi.spyOn(bugsApi, 'submitBugZentaoFields').mockImplementation(async () => {
    vi.mocked(bugsApi.getBugZentaoPush).mockResolvedValue({ ...existing, ready: false, activeJob: fieldJob, latestJob: fieldJob })
    return fieldJob
  })
  const sync = vi.spyOn(bugsApi, 'submitBugZentaoSync')
    .mockRejectedValueOnce(new Error('续同步网络中断'))
    .mockImplementationOnce(async () => {
      vi.mocked(bugsApi.getBugZentaoPush).mockResolvedValue({ ...existing, ready: false, activeJob: queued, latestJob: queued })
      return queued
    })
  const client = mount()
  await userEvent.click(await screen.findByRole('button', { name: '重试推送到禅道' }))
  await waitFor(() => expect(screen.getByRole('button', { name: '确认推送' })).toBeEnabled())
  await userEvent.click(screen.getByRole('combobox', { name: '禅道指派人' }).closest('.ant-select')!)
  await userEvent.click(await screen.findByText('开发甲 (dev)'))
  await userEvent.click(screen.getByRole('button', { name: '确认推送' }))
  await waitFor(() => expect(bugsApi.submitBugZentaoFields).toHaveBeenCalledOnce())

  vi.mocked(bugsApi.getBugZentaoPush).mockResolvedValue({ ...existing, activeJob: null, latestJob: succeededFieldJob })
  await client.invalidateQueries({ queryKey: ['bugZentaoPush', 'b1'] })

  expect(await screen.findByText('附件和正文图片续同步提交失败')).toBeInTheDocument()
  expect(screen.getByText('续同步网络中断')).toBeInTheDocument()
  expect(sync).toHaveBeenCalledOnce()
  expect(message.success).toHaveBeenCalledTimes(1)
  expect(message.error).toHaveBeenCalledWith('续同步网络中断')

  // Refetching the same succeeded field job neither repeats the toast nor loops automatically.
  await client.invalidateQueries({ queryKey: ['bugZentaoPush', 'b1'] })
  await waitFor(() => expect(bugsApi.getBugZentaoPush).toHaveBeenCalled())
  expect(sync).toHaveBeenCalledOnce()
  expect(message.success).toHaveBeenCalledTimes(1)

  // Explicit retry reuses the exact original requestId and resumes the sync job.
  await userEvent.click(screen.getByRole('button', { name: '重试继续同步' }))
  await waitFor(() => expect(sync).toHaveBeenCalledTimes(2))
  expect(sync.mock.calls[1]).toEqual(sync.mock.calls[0])
  expect(await screen.findByText('禅道同步：已提交，等待执行')).toBeInTheDocument()
  expect(screen.queryByText('附件和正文图片续同步提交失败')).not.toBeInTheDocument()
})

it('pauses retry while a sync job is active and clears only once content sync actually succeeds', async () => {
  saveFollowUp('current-owner', 'b1', { actor: 'current-owner', jobId: 'fields', requestId: 'same-request', started: false })
  const succeededFieldJob: BugZentaoJob = { ...queued, jobId: 'fields', taskType: 'zentao_bug_fields_update', jobStatus: 'succeeded' }
  vi.spyOn(bugsApi, 'getBugZentaoPush').mockResolvedValue({
    ...ready, status: 'succeeded', remoteBugId: 50, attachmentStatus: 'failed', latestJob: succeededFieldJob,
  })
  const sync = vi.spyOn(bugsApi, 'submitBugZentaoSync').mockRejectedValueOnce(new Error('响应超时'))
  const client = mount()

  expect(await screen.findByText('附件和正文图片续同步提交失败')).toBeInTheDocument()
  expect(sync).toHaveBeenCalledExactlyOnceWith('b1', { requestId: 'same-request' })

  // While an active sync job is still queued, keep the persisted requestId and pause retry.
  vi.mocked(bugsApi.getBugZentaoPush).mockResolvedValue({
    ...ready, status: 'succeeded', remoteBugId: 50, ready: false, attachmentStatus: 'failed',
    activeJob: queued, latestJob: queued,
  })
  await client.invalidateQueries({ queryKey: ['bugZentaoPush', 'b1'] })

  expect(await screen.findByText('禅道同步：已提交，等待执行')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: '重试继续同步' })).toBeDisabled()
  expect(sessionStorage.length).toBe(1)

  // Once content sync actually succeeds, settle and clear both prompt and storage.
  vi.mocked(bugsApi.getBugZentaoPush).mockResolvedValue({
    ...ready, status: 'succeeded', remoteBugId: 50, ready: true, attachmentStatus: 'succeeded',
    activeJob: null, latestJob: { ...queued, jobStatus: 'succeeded' },
  })
  await client.invalidateQueries({ queryKey: ['bugZentaoPush', 'b1'] })

  await waitFor(() => expect(screen.queryByText('附件和正文图片续同步提交失败')).not.toBeInTheDocument())
  expect(sessionStorage.length).toBe(0)
})

it('preserves follow-up requestId across an unrelated field update job and pauses retry while active', async () => {
  saveFollowUp('current-owner', 'b1', { actor: 'current-owner', jobId: 'fields-1', requestId: 'req-follow-up', started: false })
  const succeededFieldJob: BugZentaoJob = { ...queued, jobId: 'fields-1', taskType: 'zentao_bug_fields_update', jobStatus: 'succeeded' }
  const unrelatedActiveFieldJob: BugZentaoJob = { ...queued, jobId: 'fields-2', taskType: 'zentao_bug_fields_update', jobStatus: 'running' }
  const unrelatedDoneFieldJob: BugZentaoJob = { ...unrelatedActiveFieldJob, jobStatus: 'succeeded' }
  vi.spyOn(bugsApi, 'getBugZentaoPush').mockResolvedValue({
    ...ready, status: 'succeeded', remoteBugId: 50, attachmentStatus: 'failed', latestJob: succeededFieldJob,
  })
  const sync = vi.spyOn(bugsApi, 'submitBugZentaoSync')
    .mockRejectedValueOnce(new Error('首次续同步失败'))
    .mockImplementationOnce(async () => {
      vi.mocked(bugsApi.getBugZentaoPush).mockResolvedValue({
        ...ready, status: 'succeeded', remoteBugId: 50, ready: false, activeJob: queued, latestJob: queued,
      })
      return queued
    })
  const client = mount()

  expect(await screen.findByText('附件和正文图片续同步提交失败')).toBeInTheDocument()
  expect(sync).toHaveBeenCalledExactlyOnceWith('b1', { requestId: 'req-follow-up' })

  // Another member runs an unrelated pure field update job: retry is paused but NOT cleared.
  vi.mocked(bugsApi.getBugZentaoPush).mockResolvedValue({
    ...ready, status: 'succeeded', remoteBugId: 50, ready: false, attachmentStatus: 'failed',
    activeJob: unrelatedActiveFieldJob, latestJob: unrelatedActiveFieldJob,
  })
  await client.invalidateQueries({ queryKey: ['bugZentaoPush', 'b1'] })

  expect(await screen.findByText('版本和指派人修改：正在执行')).toBeInTheDocument()
  expect(screen.getByText('附件和正文图片续同步提交失败')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: '重试继续同步' })).toBeDisabled()
  expect(sessionStorage.length).toBe(1)

  // Once the unrelated field job completes, explicit retry resumes with the original requestId.
  vi.mocked(bugsApi.getBugZentaoPush).mockResolvedValue({
    ...ready, status: 'succeeded', remoteBugId: 50, ready: true, attachmentStatus: 'failed',
    activeJob: null, latestJob: unrelatedDoneFieldJob,
  })
  await client.invalidateQueries({ queryKey: ['bugZentaoPush', 'b1'] })

  await waitFor(() => expect(screen.getByRole('button', { name: '重试继续同步' })).toBeEnabled())
  await userEvent.click(screen.getByRole('button', { name: '重试继续同步' }))
  await waitFor(() => expect(sync).toHaveBeenCalledTimes(2))
  expect(sync.mock.calls[1]).toEqual(['b1', { requestId: 'req-follow-up' }])
  expect(await screen.findByText('禅道同步：已提交，等待执行')).toBeInTheDocument()
  expect(screen.queryByText('附件和正文图片续同步提交失败')).not.toBeInTheDocument()
  expect(sessionStorage.length).toBe(0)
})

it('restores actionable retry with the persisted requestId after re-entering past an unrelated field job', async () => {
  saveFollowUp('current-owner', 'b1', { actor: 'current-owner', jobId: 'fields-1', requestId: 'req-reenter', started: false })
  const succeededFieldJob: BugZentaoJob = { ...queued, jobId: 'fields-1', taskType: 'zentao_bug_fields_update', jobStatus: 'succeeded' }
  const unrelatedDoneFieldJob: BugZentaoJob = { ...queued, jobId: 'fields-2', taskType: 'zentao_bug_fields_update', jobStatus: 'succeeded' }
  vi.spyOn(bugsApi, 'getBugZentaoPush').mockResolvedValue({
    ...ready, status: 'succeeded', remoteBugId: 50, attachmentStatus: 'failed', latestJob: succeededFieldJob,
  })
  const sync = vi.spyOn(bugsApi, 'submitBugZentaoSync')
    .mockRejectedValueOnce(new Error('网络抖动'))
    .mockImplementationOnce(async () => {
      vi.mocked(bugsApi.getBugZentaoPush).mockResolvedValue({
        ...ready, status: 'succeeded', remoteBugId: 50, ready: false, activeJob: queued, latestJob: queued,
      })
      return queued
    })
  mount()

  expect(await screen.findByText('附件和正文图片续同步提交失败')).toBeInTheDocument()
  expect(sync).toHaveBeenCalledExactlyOnceWith('b1', { requestId: 'req-reenter' })

  // Leave page; meanwhile an unrelated pure field job completes, then user re-enters the bug page.
  cleanup()
  vi.mocked(bugsApi.getBugZentaoPush).mockResolvedValue({
    ...ready, status: 'succeeded', remoteBugId: 50, ready: true, attachmentStatus: 'failed',
    activeJob: null, latestJob: unrelatedDoneFieldJob,
  })
  mount()

  expect(await screen.findByText('附件和正文图片续同步提交失败')).toBeInTheDocument()
  expect(screen.getByText('网络抖动')).toBeInTheDocument()
  expect(sync).toHaveBeenCalledTimes(1)

  await userEvent.click(screen.getByRole('button', { name: '重试继续同步' }))
  await waitFor(() => expect(sync).toHaveBeenCalledTimes(2))
  expect(sync.mock.calls[1]).toEqual(['b1', { requestId: 'req-reenter' }])
  expect(screen.queryByText('附件和正文图片续同步提交失败')).not.toBeInTheDocument()
  expect(sessionStorage.length).toBe(0)
})

it.each(['failed', 'canceled'] as const)(
  'does not clear the persisted follow-up when an unrelated content sync job is %s',
  async (terminalStatus) => {
    saveFollowUp('current-owner', 'b1', { actor: 'current-owner', jobId: 'fields-1', requestId: 'req-keep', started: false })
    const succeededFieldJob: BugZentaoJob = { ...queued, jobId: 'fields-1', taskType: 'zentao_bug_fields_update', jobStatus: 'succeeded' }
    const unrelatedSyncJob: BugZentaoJob = {
      ...queued, jobId: 'other-sync', taskType: 'zentao_bug_sync', jobStatus: terminalStatus,
    }
    vi.spyOn(bugsApi, 'getBugZentaoPush').mockResolvedValue({
      ...ready, status: 'succeeded', remoteBugId: 50, attachmentStatus: 'failed', latestJob: succeededFieldJob,
    })
    const sync = vi.spyOn(bugsApi, 'submitBugZentaoSync')
      .mockRejectedValueOnce(new Error('续同步暂时失败'))
      .mockImplementationOnce(async () => {
        vi.mocked(bugsApi.getBugZentaoPush).mockResolvedValue({
          ...ready, status: 'succeeded', remoteBugId: 50, ready: false, activeJob: queued, latestJob: queued,
        })
        return queued
      })
    const client = mount()

    expect(await screen.findByText('附件和正文图片续同步提交失败')).toBeInTheDocument()
    expect(sync).toHaveBeenCalledExactlyOnceWith('b1', { requestId: 'req-keep' })

    // Another sync fails or is canceled: content is still not synced, so follow-up & requestId stay intact.
    vi.mocked(bugsApi.getBugZentaoPush).mockResolvedValue({
      ...ready, status: 'succeeded', remoteBugId: 50, ready: true, attachmentStatus: 'failed',
      activeJob: null, latestJob: unrelatedSyncJob,
    })
    await client.invalidateQueries({ queryKey: ['bugZentaoPush', 'b1'] })

    await waitFor(() => expect(screen.getByRole('button', { name: '重试继续同步' })).toBeEnabled())
    expect(screen.getByText('附件和正文图片续同步提交失败')).toBeInTheDocument()
    expect(sessionStorage.length).toBe(1)

    await userEvent.click(screen.getByRole('button', { name: '重试继续同步' }))
    await waitFor(() => expect(sync).toHaveBeenCalledTimes(2))
    expect(sync.mock.calls[1]).toEqual(['b1', { requestId: 'req-keep' }])
    expect(screen.queryByText('附件和正文图片续同步提交失败')).not.toBeInTheDocument()
    expect(sessionStorage.length).toBe(0)
  },
)

it.each(['success', 'failure'] as const)(
  'ignores late %s of an old F1 follow-up from an unmounted instance without clobbering newer F2 storage or cache',
  async (outcome) => {
    saveFollowUp('current-owner', 'b1', { actor: 'current-owner', jobId: 'fields-1', requestId: 'req-f1', started: false })
    const succeededF1: BugZentaoJob = { ...queued, jobId: 'fields-1', taskType: 'zentao_bug_fields_update', jobStatus: 'succeeded' }
    const activeF2: BugZentaoJob = { ...queued, jobId: 'fields-2', taskType: 'zentao_bug_fields_update', jobStatus: 'queued' }
    const oldSyncResult: BugZentaoJob = { ...queued, jobId: 'sync-from-f1', taskType: 'zentao_bug_sync', jobStatus: 'queued' }
    const f1Deferred = deferred<BugZentaoJob>()
    vi.spyOn(bugsApi, 'getBugZentaoPush').mockResolvedValue({
      ...ready, status: 'succeeded', remoteBugId: 50, attachmentStatus: 'failed', latestJob: succeededF1,
    })
    const sync = vi.spyOn(bugsApi, 'submitBugZentaoSync').mockReturnValueOnce(f1Deferred.promise)

    // Instance 1 mounts and starts F1 follow-up sync (in flight).
    mount()
    await waitFor(() => expect(sync).toHaveBeenCalledExactlyOnceWith('b1', { requestId: 'req-f1' }))

    // Unmount instance 1; meanwhile a newer F2 confirmation replaces sessionStorage and cache.
    cleanup()
    saveFollowUp('current-owner', 'b1', { actor: 'current-owner', jobId: 'fields-2', requestId: 'req-f2', started: false })
    vi.mocked(bugsApi.getBugZentaoPush).mockResolvedValue({
      ...ready, status: 'succeeded', remoteBugId: 50, ready: false, attachmentStatus: 'failed',
      activeJob: activeF2, latestJob: activeF2,
    })
    const client2 = mount()
    expect(await screen.findByText('版本和指派人修改：已提交，等待执行')).toBeInTheDocument()
    vi.mocked(message.info).mockClear()
    vi.mocked(message.error).mockClear()

    // Old F1 settles late: must NOT delete/overwrite F2 requestId, cache, or UI.
    if (outcome === 'success') f1Deferred.resolve(oldSyncResult)
    else f1Deferred.reject(new Error('旧F1迟到失败'))
    await Promise.resolve()
    await Promise.resolve()

    expect(readFollowUp('current-owner', 'b1')).toMatchObject({ jobId: 'fields-2', requestId: 'req-f2' })
    expect(client2.getQueryData<BugZentaoPush>(['bugZentaoPush', 'b1'])?.activeJob?.jobId).toBe('fields-2')
    expect(message.info).not.toHaveBeenCalled()
    expect(message.error).not.toHaveBeenCalled()
    expect(screen.queryByText('旧F1迟到失败')).not.toBeInTheDocument()
  },
)

it.each(['unrelated_fields', 'unrelated_sync_failed', 'unrelated_sync_active'] as const)(
  'keeps an unverified queued F1 pending verification without unlocking retry when masked by %s',
  async (scenario) => {
    // User left while F1 was still queued (e.g. F1 later failed/canceled externally but was masked by another job).
    saveFollowUp('current-owner', 'b1', { actor: 'current-owner', jobId: 'fields-1', requestId: 'req-unverified', started: false })
    const unrelatedDoneFields: BugZentaoJob = { ...queued, jobId: 'fields-2', taskType: 'zentao_bug_fields_update', jobStatus: 'succeeded' }
    const unrelatedFailedSync: BugZentaoJob = { ...queued, jobId: 'sync-other', taskType: 'zentao_bug_sync', jobStatus: 'failed' }
    const unrelatedRunningSync: BugZentaoJob = { ...queued, jobId: 'sync-other', taskType: 'zentao_bug_sync', jobStatus: 'running' }
    const unrelatedCanceledSync: BugZentaoJob = { ...unrelatedRunningSync, jobStatus: 'canceled' }

    const initialJob = scenario === 'unrelated_fields'
      ? unrelatedDoneFields
      : scenario === 'unrelated_sync_failed'
        ? unrelatedFailedSync
        : unrelatedRunningSync

    vi.spyOn(bugsApi, 'getBugZentaoPush').mockResolvedValue({
      ...ready,
      status: 'succeeded',
      remoteBugId: 50,
      ready: scenario !== 'unrelated_sync_active',
      attachmentStatus: 'failed',
      activeJob: scenario === 'unrelated_sync_active' ? initialJob : null,
      latestJob: initialJob,
    })
    const sync = vi.spyOn(bugsApi, 'submitBugZentaoSync').mockImplementationOnce(async () => {
      vi.mocked(bugsApi.getBugZentaoPush).mockResolvedValue({
        ...ready, status: 'succeeded', remoteBugId: 50, ready: false, activeJob: queued, latestJob: queued,
      })
      return queued
    })

    const client = mount()
    expect(await screen.findByText('原字段修改任务结果待核对')).toBeInTheDocument()
    // Never auto-submits, never offers "重试继续同步", and never flips fieldsSucceeded to true.
    expect(sync).not.toHaveBeenCalled()
    expect(screen.queryByRole('button', { name: '重试继续同步' })).not.toBeInTheDocument()
    expect(readFollowUp('current-owner', 'b1')).toMatchObject({
      jobId: 'fields-1',
      requestId: 'req-unverified',
      fieldsSucceeded: false,
    })

    if (scenario === 'unrelated_sync_active') {
      expect(screen.getByRole('button', { name: '重试推送到禅道' })).toBeDisabled()
      vi.mocked(bugsApi.getBugZentaoPush).mockResolvedValue({
        ...ready, status: 'succeeded', remoteBugId: 50, ready: true, attachmentStatus: 'failed',
        activeJob: null, latestJob: unrelatedCanceledSync,
      })
      await client.invalidateQueries({ queryKey: ['bugZentaoPush', 'b1'] })
      await waitFor(() => expect(screen.getByRole('button', { name: '重试推送到禅道' })).toBeEnabled())
      expect(sync).not.toHaveBeenCalled()
      expect(screen.queryByRole('button', { name: '重试继续同步' })).not.toBeInTheDocument()
    } else {
      expect(screen.getByRole('button', { name: '重试推送到禅道' })).toBeEnabled()
    }

    // User can still run the existing independent content sync entry from the push modal.
    await userEvent.click(screen.getByRole('button', { name: '重试推送到禅道' }))
    await waitFor(() => expect(screen.getByRole('button', { name: '确认推送' })).toBeEnabled())
    await userEvent.click(screen.getByRole('button', { name: '确认推送' }))
    await waitFor(() => expect(sync).toHaveBeenCalledOnce())
    expect(sync.mock.calls[0][1].requestId).not.toBe('req-unverified')
    expect(screen.queryByText('原字段修改任务结果待核对')).not.toBeInTheDocument()
    expect(sessionStorage.length).toBe(0)
  },
)

it('persists a late 202 from the first fields POST after leaving so re-entering continues once fields succeed', async () => {
  const existing: BugZentaoPush = { ...ready, status: 'succeeded', remoteBugId: 50, attachmentStatus: 'failed' }
  const fieldJob: BugZentaoJob = { ...queued, jobId: 'fields-late-202', taskType: 'zentao_bug_fields_update' }
  const fieldsDeferred = deferred<BugZentaoJob>()
  vi.spyOn(bugsApi, 'getBugZentaoPush').mockResolvedValue(existing)
  const fields = vi.spyOn(bugsApi, 'submitBugZentaoFields').mockReturnValueOnce(fieldsDeferred.promise)
  const sync = vi.spyOn(bugsApi, 'submitBugZentaoSync').mockResolvedValue(queued)

  // Instance 1 submits fields + pending content sync confirmation, then user leaves before 202 arrives.
  const client1 = mount()
  await userEvent.click(await screen.findByRole('button', { name: '重试推送到禅道' }))
  await waitFor(() => expect(screen.getByRole('button', { name: '确认推送' })).toBeEnabled())
  await userEvent.click(screen.getByRole('combobox', { name: '禅道指派人' }).closest('.ant-select')!)
  await userEvent.click(await screen.findByText('开发甲 (dev)'))
  await userEvent.click(screen.getByRole('button', { name: '确认推送' }))
  await waitFor(() => expect(fields).toHaveBeenCalledOnce())

  cleanup()
  vi.mocked(message.info).mockClear()

  // 202 arrives after unmount: persists the confirmed follow-up without writing stale cache or toast.
  fieldsDeferred.resolve(fieldJob)
  await waitFor(() => expect(readFollowUp('current-owner', 'b1')).not.toBeNull())

  const persisted = readFollowUp('current-owner', 'b1')
  expect(persisted).toMatchObject({ jobId: 'fields-late-202', fieldsSucceeded: false })
  expect(persisted?.requestId).toBeTruthy()
  expect(message.info).not.toHaveBeenCalled()
  expect(client1.getQueryData<BugZentaoPush>(['bugZentaoPush', 'b1'])?.activeJob).toBeUndefined()

  // Re-enter after fields-late-202 succeeds: automatically continues with the persisted requestId.
  vi.mocked(bugsApi.getBugZentaoPush).mockResolvedValue({
    ...existing, activeJob: null, latestJob: { ...fieldJob, jobStatus: 'succeeded' },
  })
  mount()
  await waitFor(() => expect(sync).toHaveBeenCalledExactlyOnceWith('b1', { requestId: persisted!.requestId }))
})

it('does not let a late 202 from an older fields POST overwrite a newer confirmation', async () => {
  const existing: BugZentaoPush = { ...ready, status: 'succeeded', remoteBugId: 50, attachmentStatus: 'failed' }
  const fieldJob1: BugZentaoJob = { ...queued, jobId: 'fields-old', taskType: 'zentao_bug_fields_update' }
  const fields1Deferred = deferred<BugZentaoJob>()
  vi.spyOn(bugsApi, 'getBugZentaoPush').mockResolvedValue(existing)
  const fields = vi.spyOn(bugsApi, 'submitBugZentaoFields').mockReturnValueOnce(fields1Deferred.promise)

  mount()
  await userEvent.click(await screen.findByRole('button', { name: '重试推送到禅道' }))
  await waitFor(() => expect(screen.getByRole('button', { name: '确认推送' })).toBeEnabled())
  await userEvent.click(screen.getByRole('combobox', { name: '禅道指派人' }).closest('.ant-select')!)
  await userEvent.click(await screen.findByText('开发甲 (dev)'))
  await userEvent.click(screen.getByRole('button', { name: '确认推送' }))
  await waitFor(() => expect(fields).toHaveBeenCalledOnce())

  // Leave and establish a newer confirmation F2 before old fields-old 202 arrives.
  cleanup()
  saveFollowUp('current-owner', 'b1', { actor: 'current-owner', jobId: 'fields-new', requestId: 'req-new', started: false })

  fields1Deferred.resolve(fieldJob1)
  await new Promise(resolve => setTimeout(resolve, 0))

  expect(readFollowUp('current-owner', 'b1')).toMatchObject({ jobId: 'fields-new', requestId: 'req-new' })
})

it.each(['succeeded', 'unknown'] as const)(
  'wakes a reopened instance whose polling stopped on terminal %s when the delayed first 202 finally lands',
  async (terminalStatus) => {
    const existing: BugZentaoPush = { ...ready, status: 'succeeded', remoteBugId: 50, attachmentStatus: 'failed' }
    const queuedFieldJob: BugZentaoJob = { ...queued, jobId: 'fields-reopened-202', taskType: 'zentao_bug_fields_update' }
    const terminalFieldJob: BugZentaoJob = { ...queuedFieldJob, jobStatus: terminalStatus }
    const fieldsDeferred = deferred<BugZentaoJob>()
    vi.spyOn(bugsApi, 'getBugZentaoPush').mockResolvedValue(existing)
    const fields = vi.spyOn(bugsApi, 'submitBugZentaoFields').mockReturnValueOnce(fieldsDeferred.promise)
    const sync = vi.spyOn(bugsApi, 'submitBugZentaoSync').mockImplementation(async () => {
      vi.mocked(bugsApi.getBugZentaoPush).mockResolvedValue({
        ...existing, ready: false, activeJob: queued, latestJob: queued,
      })
      return queued
    })

    // Instance 1 submits fields + pending content sync, then user leaves BEFORE 202 arrives.
    mount()
    await userEvent.click(await screen.findByRole('button', { name: '重试推送到禅道' }))
    await waitFor(() => expect(screen.getByRole('button', { name: '确认推送' })).toBeEnabled())
    await userEvent.click(screen.getByRole('combobox', { name: '禅道指派人' }).closest('.ant-select')!)
    await userEvent.click(await screen.findByText('开发甲 (dev)'))
    await userEvent.click(screen.getByRole('button', { name: '确认推送' }))
    await waitFor(() => expect(fields).toHaveBeenCalledOnce())

    cleanup()
    vi.mocked(message.info).mockClear()

    // User re-opens BEFORE the delayed 202 arrives, and GET already observes the terminal field job (polling stopped).
    vi.mocked(bugsApi.getBugZentaoPush).mockResolvedValue({
      ...existing, activeJob: null, latestJob: terminalFieldJob,
    })
    const client2 = mount()
    expect(
      await screen.findByText(
        terminalStatus === 'succeeded' ? '版本和指派人修改：已完成' : '版本和指派人修改：结果待核对',
      ),
    ).toBeInTheDocument()
    expect(readFollowUp('current-owner', 'b1')).toBeNull()
    expect(sync).not.toHaveBeenCalled()

    // Capture the persisted requestId the instant commitConfirmationFollowUp writes storage.
    let persistedRequestId: string | null = null
    const originalSetItem = Storage.prototype.setItem
    const setItemSpy = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(function (
      this: Storage,
      storageKey: string,
      storageValue: string,
    ) {
      originalSetItem.call(this, storageKey, storageValue)
      if (!persistedRequestId && storageKey.includes('mtx:zentao-follow-up:')) {
        persistedRequestId = (JSON.parse(storageValue) as { requestId?: string }).requestId ?? null
      }
    })

    // Delayed 202 from instance 1 lands: wakes instance 2 without letting old instance 1 write stale cache/toast.
    fieldsDeferred.resolve(queuedFieldJob)

    if (terminalStatus === 'succeeded') {
      await waitFor(() => expect(sync).toHaveBeenCalledTimes(1))
      expect(persistedRequestId).toBeTruthy()
      expect(sync).toHaveBeenCalledExactlyOnceWith('b1', { requestId: persistedRequestId })
      // Subsequent refetch does not duplicate the submission.
      await client2.invalidateQueries({ queryKey: ['bugZentaoPush', 'b1'] })
      await new Promise(resolve => setTimeout(resolve, 0))
      expect(sync).toHaveBeenCalledTimes(1)
    } else {
      await waitFor(() => expect(persistedRequestId).toBeTruthy())
      await waitFor(() => expect(readFollowUp('current-owner', 'b1')).toBeNull())
      expect(sync).not.toHaveBeenCalled()
      expect(message.info).not.toHaveBeenCalled()
      expect(client2.getQueryData<BugZentaoPush>(['bugZentaoPush', 'b1'])?.latestJob?.jobStatus).toBe('unknown')
    }
    setItemSpy.mockRestore()
  },
)

it.each(['succeeded', 'unknown'] as const)(
  'reconciles a restored failed R1 to a delayed newer F2 202 when reopened on terminal %s',
  async (terminalStatus) => {
    const existing: BugZentaoPush = { ...ready, status: 'succeeded', remoteBugId: 50, attachmentStatus: 'failed' }
    const queuedF2: BugZentaoJob = { ...queued, jobId: 'fields-f2', taskType: 'zentao_bug_fields_update' }
    const terminalF2: BugZentaoJob = { ...queuedF2, jobStatus: terminalStatus }
    const fieldsDeferred = deferred<BugZentaoJob>()
    saveFollowUp('current-owner', 'b1', {
      actor: 'current-owner', jobId: 'fields-r1', requestId: 'req-r1',
      started: true, fieldsSucceeded: true, errorMessage: '旧 R1 续同步失败',
    })
    vi.spyOn(bugsApi, 'getBugZentaoPush').mockResolvedValue(existing)
    const fields = vi.spyOn(bugsApi, 'submitBugZentaoFields').mockReturnValueOnce(fieldsDeferred.promise)
    const sync = vi.spyOn(bugsApi, 'submitBugZentaoSync').mockImplementation(async () => {
      vi.mocked(bugsApi.getBugZentaoPush).mockResolvedValue({
        ...existing, ready: false, activeJob: queued, latestJob: queued,
      })
      return queued
    })

    // Instance 1 has R1 in storage, confirms a newer fields update F2, and leaves before 202 arrives.
    mount()
    expect(await screen.findByText('旧 R1 续同步失败')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: '重试推送到禅道' }))
    await waitFor(() => expect(screen.getByRole('button', { name: '确认推送' })).toBeEnabled())
    await userEvent.click(screen.getByRole('combobox', { name: '禅道指派人' }).closest('.ant-select')!)
    await userEvent.click(await screen.findByText('开发甲 (dev)'))
    await userEvent.click(screen.getByRole('button', { name: '确认推送' }))
    await waitFor(() => expect(fields).toHaveBeenCalledOnce())

    cleanup()
    vi.mocked(message.info).mockClear()
    vi.mocked(message.error).mockClear()

    // Reopen before F2 202 lands: instance 2 restores R1 into local state/ref while GET already sees terminal F2.
    vi.mocked(bugsApi.getBugZentaoPush).mockResolvedValue({
      ...existing, activeJob: null, latestJob: terminalF2,
    })
    const client2 = mount()
    expect(
      await screen.findByText(
        terminalStatus === 'succeeded' ? '版本和指派人修改：已完成' : '版本和指派人修改：结果待核对',
      ),
    ).toBeInTheDocument()
    expect(await screen.findByText('旧 R1 续同步失败')).toBeInTheDocument()
    expect(readFollowUp('current-owner', 'b1')).toMatchObject({ jobId: 'fields-r1', requestId: 'req-r1' })
    expect(sync).not.toHaveBeenCalled()

    // Capture the persisted R2 requestId when F2's delayed 202 commits to storage.
    let persistedR2RequestId: string | null = null
    const originalSetItem = Storage.prototype.setItem
    const setItemSpy = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(function (
      this: Storage,
      storageKey: string,
      storageValue: string,
    ) {
      originalSetItem.call(this, storageKey, storageValue)
      if (!persistedR2RequestId && storageKey.includes('mtx:zentao-follow-up:')) {
        const parsed = JSON.parse(storageValue) as { requestId?: string }
        if (parsed.requestId && parsed.requestId !== 'req-r1') persistedR2RequestId = parsed.requestId
      }
    })

    fieldsDeferred.resolve(queuedF2)

    if (terminalStatus === 'succeeded') {
      await waitFor(() => expect(sync).toHaveBeenCalledTimes(1))
      expect(persistedR2RequestId).toBeTruthy()
      expect(persistedR2RequestId).not.toBe('req-r1')
      expect(sync).toHaveBeenCalledExactlyOnceWith('b1', { requestId: persistedR2RequestId })
      expect(screen.queryByText('旧 R1 续同步失败')).not.toBeInTheDocument()
      await client2.invalidateQueries({ queryKey: ['bugZentaoPush', 'b1'] })
      await new Promise(resolve => setTimeout(resolve, 0))
      expect(sync).toHaveBeenCalledTimes(1)
    } else {
      await waitFor(() => expect(persistedR2RequestId).toBeTruthy())
      await waitFor(() => expect(readFollowUp('current-owner', 'b1')).toBeNull())
      await waitFor(() => expect(screen.queryByText('旧 R1 续同步失败')).not.toBeInTheDocument())
      expect(sync).not.toHaveBeenCalled()
      expect(message.info).not.toHaveBeenCalled()
      expect(client2.getQueryData<BugZentaoPush>(['bugZentaoPush', 'b1'])?.latestJob?.jobStatus).toBe('unknown')
    }
    setItemSpy.mockRestore()
  },
)

it('prevents a stale R1 retry or late R1 failure from overriding a newer F2 confirmation', async () => {
  const existing: BugZentaoPush = { ...ready, status: 'succeeded', remoteBugId: 50, attachmentStatus: 'failed' }
  const queuedF2: BugZentaoJob = { ...queued, jobId: 'fields-f2', taskType: 'zentao_bug_fields_update' }
  const succeededF2: BugZentaoJob = { ...queuedF2, jobStatus: 'succeeded' }
  const fieldsDeferred = deferred<BugZentaoJob>()
  const r1SyncDeferred = deferred<BugZentaoJob>()
  saveFollowUp('current-owner', 'b1', {
    actor: 'current-owner', jobId: 'fields-r1', requestId: 'req-r1',
    started: true, fieldsSucceeded: true, errorMessage: '旧 R1 续同步失败',
  })
  vi.spyOn(bugsApi, 'getBugZentaoPush').mockResolvedValue(existing)
  const fields = vi.spyOn(bugsApi, 'submitBugZentaoFields').mockReturnValueOnce(fieldsDeferred.promise)
  const sync = vi.spyOn(bugsApi, 'submitBugZentaoSync')
    .mockReturnValueOnce(r1SyncDeferred.promise)
    .mockImplementationOnce(async () => {
      vi.mocked(bugsApi.getBugZentaoPush).mockResolvedValue({
        ...existing, ready: false, activeJob: queued, latestJob: queued,
      })
      return queued
    })

  // Instance 1 starts F2 and unmounts before 202 arrives.
  mount()
  expect(await screen.findByText('旧 R1 续同步失败')).toBeInTheDocument()
  await userEvent.click(screen.getByRole('button', { name: '重试推送到禅道' }))
  await waitFor(() => expect(screen.getByRole('button', { name: '确认推送' })).toBeEnabled())
  await userEvent.click(screen.getByRole('combobox', { name: '禅道指派人' }).closest('.ant-select')!)
  await userEvent.click(await screen.findByText('开发甲 (dev)'))
  await userEvent.click(screen.getByRole('button', { name: '确认推送' }))
  await waitFor(() => expect(fields).toHaveBeenCalledOnce())
  cleanup()

  // Instance 2 mounts and starts retrying R1 while F2 is still pending its 202.
  const client2 = mount()
  expect(await screen.findByText('旧 R1 续同步失败')).toBeInTheDocument()
  await userEvent.click(screen.getByRole('button', { name: '重试继续同步' }))
  await waitFor(() => expect(sync).toHaveBeenCalledExactlyOnceWith('b1', { requestId: 'req-r1' }))
  vi.mocked(message.error).mockClear()

  // F2's delayed 202 lands while R1 retry is still in flight; storage and ref switch to R2.
  vi.mocked(bugsApi.getBugZentaoPush).mockResolvedValue({
    ...existing, ready: false, activeJob: queuedF2, latestJob: queuedF2,
  })
  await client2.invalidateQueries({ queryKey: ['bugZentaoPush', 'b1'] })
  fieldsDeferred.resolve(queuedF2)
  await waitFor(() => expect(readFollowUp('current-owner', 'b1')?.jobId).toBe('fields-f2'))
  const persistedR2 = readFollowUp('current-owner', 'b1')!
  expect(persistedR2.requestId).not.toBe('req-r1')

  // Stale R1 retry fails late: must NOT overwrite R2 in storage, UI, or block R2 when F2 succeeds.
  r1SyncDeferred.reject(new Error('旧 R1 迟到失败'))
  await new Promise(resolve => setTimeout(resolve, 0))
  expect(readFollowUp('current-owner', 'b1')).toMatchObject({ jobId: 'fields-f2', requestId: persistedR2.requestId })
  expect(message.error).not.toHaveBeenCalled()
  expect(screen.queryByText('旧 R1 迟到失败')).not.toBeInTheDocument()

  // When F2 succeeds, R2 auto-submits once with its own requestId.
  vi.mocked(bugsApi.getBugZentaoPush).mockResolvedValue({
    ...existing, activeJob: null, latestJob: succeededF2,
  })
  await client2.invalidateQueries({ queryKey: ['bugZentaoPush', 'b1'] })
  await waitFor(() => expect(sync).toHaveBeenCalledTimes(2))
  expect(sync.mock.calls[1]).toEqual(['b1', { requestId: persistedR2.requestId }])
})

it('reconciles against storage inside explicit retry so a stale R1 ref cannot submit after R2 replaces storage', async () => {
  const existing: BugZentaoPush = { ...ready, status: 'succeeded', remoteBugId: 50, attachmentStatus: 'failed' }
  const unknownF2: BugZentaoJob = { ...queued, jobId: 'fields-f2', taskType: 'zentao_bug_fields_update', jobStatus: 'unknown' }
  saveFollowUp('current-owner', 'b1', {
    actor: 'current-owner', jobId: 'fields-r1', requestId: 'req-r1',
    started: true, fieldsSucceeded: true, errorMessage: '旧 R1 续同步失败',
  })
  vi.spyOn(bugsApi, 'getBugZentaoPush').mockResolvedValue({
    ...existing, activeJob: null, latestJob: unknownF2,
  })
  const sync = vi.spyOn(bugsApi, 'submitBugZentaoSync').mockResolvedValue(queued)

  mount()
  expect(await screen.findByText('旧 R1 续同步失败')).toBeInTheDocument()
  const retryButton = screen.getByRole('button', { name: '重试继续同步' })

  // Storage is replaced by a newer unconfirmed R2 without triggering a React re-render first.
  saveFollowUp('current-owner', 'b1', {
    actor: 'current-owner', jobId: 'fields-f2', requestId: 'req-r2', started: false,
  })

  // Clicking the still-visible R1 retry button reconciles to R2, sees F2 unknown veto, and refuses to submit R1 or R2.
  await userEvent.click(retryButton)
  await waitFor(() => expect(screen.queryByText('旧 R1 续同步失败')).not.toBeInTheDocument())
  expect(readFollowUp('current-owner', 'b1')).toBeNull()
  expect(sync).not.toHaveBeenCalled()
})

it('refetches once when reopened GET saw an old terminal job before a delayed F2 202 lands, then continues with R2', async () => {
  const existing: BugZentaoPush = { ...ready, status: 'succeeded', remoteBugId: 50, attachmentStatus: 'failed' }
  const oldTerminalJob: BugZentaoJob = {
    ...queued, jobId: 'fields-old', taskType: 'zentao_bug_fields_update', jobStatus: 'succeeded',
  }
  const queuedF2: BugZentaoJob = { ...queued, jobId: 'fields-f2', taskType: 'zentao_bug_fields_update' }
  const succeededF2: BugZentaoJob = { ...queuedF2, jobStatus: 'succeeded' }
  const fieldsDeferred = deferred<BugZentaoJob>()
  const refetchDeferred = deferred<BugZentaoPush>()
  vi.spyOn(bugsApi, 'getBugZentaoPush').mockResolvedValue(existing)
  const fields = vi.spyOn(bugsApi, 'submitBugZentaoFields').mockReturnValueOnce(fieldsDeferred.promise)
  const sync = vi.spyOn(bugsApi, 'submitBugZentaoSync').mockImplementation(async () => {
    vi.mocked(bugsApi.getBugZentaoPush).mockResolvedValue({
      ...existing, ready: false, activeJob: queued, latestJob: queued,
    })
    return queued
  })

  // Instance 1 submits F2 and leaves before 202 arrives.
  mount()
  await userEvent.click(await screen.findByRole('button', { name: '重试推送到禅道' }))
  await waitFor(() => expect(screen.getByRole('button', { name: '确认推送' })).toBeEnabled())
  await userEvent.click(screen.getByRole('combobox', { name: '禅道指派人' }).closest('.ant-select')!)
  await userEvent.click(await screen.findByText('开发甲 (dev)'))
  await userEvent.click(screen.getByRole('button', { name: '确认推送' }))
  await waitFor(() => expect(fields).toHaveBeenCalledOnce())
  cleanup()
  vi.mocked(message.info).mockClear()

  // Reopen before 202 arrives: GET sees only the old terminal job, so polling is stopped.
  const getPush = vi.mocked(bugsApi.getBugZentaoPush)
  getPush.mockResolvedValue({ ...existing, activeJob: null, latestJob: oldTerminalJob })
  const client2 = mount()
  expect(await screen.findByText('版本和指派人修改：已完成')).toBeInTheDocument()
  expect(readFollowUp('current-owner', 'b1')).toBeNull()
  const callsBefore202 = getPush.mock.calls.length

  // Hold the targeted refetch to verify unmounted instance 1 does NOT write its queued 202 into cache.
  getPush.mockReturnValueOnce(refetchDeferred.promise)
  fieldsDeferred.resolve(queuedF2)
  await waitFor(() => expect(readFollowUp('current-owner', 'b1')?.jobId).toBe('fields-f2'))
  const persistedR2 = readFollowUp('current-owner', 'b1')!
  await waitFor(() => expect(getPush).toHaveBeenCalledTimes(callsBefore202 + 1))
  expect(client2.getQueryData<BugZentaoPush>(['bugZentaoPush', 'b1'])?.activeJob).toBeNull()
  expect(client2.getQueryData<BugZentaoPush>(['bugZentaoPush', 'b1'])?.latestJob?.jobId).toBe('fields-old')
  expect(message.info).not.toHaveBeenCalled()
  expect(sync).not.toHaveBeenCalled()

  // Targeted refetch resolves with F2 queued (resuming active status from server), then F2 succeeds and continues once with R2.
  getPush.mockResolvedValue({ ...existing, ready: false, activeJob: queuedF2, latestJob: queuedF2 })
  refetchDeferred.resolve({ ...existing, ready: false, activeJob: queuedF2, latestJob: queuedF2 })
  expect(await screen.findByText('版本和指派人修改：已提交，等待执行')).toBeInTheDocument()
  expect(sync).not.toHaveBeenCalled()

  getPush.mockResolvedValue({ ...existing, activeJob: null, latestJob: succeededF2 })
  await client2.invalidateQueries({ queryKey: ['bugZentaoPush', 'b1'] })
  await waitFor(() => expect(sync).toHaveBeenCalledExactlyOnceWith('b1', { requestId: persistedR2.requestId }))
})

it('deduplicates targeted refetch for the same delayed F2 requestId when server still reports an unrelated job', async () => {
  const existing: BugZentaoPush = { ...ready, status: 'succeeded', remoteBugId: 50, attachmentStatus: 'failed' }
  const oldTerminalJob: BugZentaoJob = {
    ...queued, jobId: 'fields-old', taskType: 'zentao_bug_fields_update', jobStatus: 'succeeded',
  }
  const queuedF2: BugZentaoJob = { ...queued, jobId: 'fields-f2', taskType: 'zentao_bug_fields_update' }
  const fieldsDeferred = deferred<BugZentaoJob>()
  vi.spyOn(bugsApi, 'getBugZentaoPush').mockResolvedValue(existing)
  const fields = vi.spyOn(bugsApi, 'submitBugZentaoFields').mockReturnValueOnce(fieldsDeferred.promise)
  const sync = vi.spyOn(bugsApi, 'submitBugZentaoSync').mockResolvedValue(queued)

  mount()
  await userEvent.click(await screen.findByRole('button', { name: '重试推送到禅道' }))
  await waitFor(() => expect(screen.getByRole('button', { name: '确认推送' })).toBeEnabled())
  await userEvent.click(screen.getByRole('combobox', { name: '禅道指派人' }).closest('.ant-select')!)
  await userEvent.click(await screen.findByText('开发甲 (dev)'))
  await userEvent.click(screen.getByRole('button', { name: '确认推送' }))
  await waitFor(() => expect(fields).toHaveBeenCalledOnce())
  cleanup()

  const getPush = vi.mocked(bugsApi.getBugZentaoPush)
  const staleResponse: BugZentaoPush = { ...existing, activeJob: null, latestJob: oldTerminalJob }
  getPush.mockResolvedValue(staleResponse)
  mount()
  expect(await screen.findByText('版本和指派人修改：已完成')).toBeInTheDocument()
  const callsBefore202 = getPush.mock.calls.length

  fieldsDeferred.resolve(queuedF2)
  await waitFor(() => expect(getPush).toHaveBeenCalledTimes(callsBefore202 + 1))
  expect(await screen.findByText('原字段修改任务结果待核对')).toBeInTheDocument()
  await new Promise(resolve => setTimeout(resolve, 0))
  expect(getPush).toHaveBeenCalledTimes(callsBefore202 + 1)
  expect(sync).not.toHaveBeenCalled()
})

it('uses a fresh independent requestId instead of replaying a late-failed R1 key after F2 is unknown', async () => {
  const existing: BugZentaoPush = { ...ready, status: 'succeeded', remoteBugId: 50, attachmentStatus: 'failed' }
  const queuedF2: BugZentaoJob = { ...queued, jobId: 'fields-f2', taskType: 'zentao_bug_fields_update' }
  const unknownF2: BugZentaoJob = { ...queuedF2, jobStatus: 'unknown' }
  const fieldsDeferred = deferred<BugZentaoJob>()
  const r1SyncDeferred = deferred<BugZentaoJob>()
  saveFollowUp('current-owner', 'b1', {
    actor: 'current-owner', jobId: 'fields-r1', requestId: 'req-r1',
    started: true, fieldsSucceeded: true, errorMessage: '旧 R1 续同步失败',
  })
  vi.spyOn(bugsApi, 'getBugZentaoPush').mockResolvedValue(existing)
  const fields = vi.spyOn(bugsApi, 'submitBugZentaoFields').mockReturnValueOnce(fieldsDeferred.promise)
  const sync = vi.spyOn(bugsApi, 'submitBugZentaoSync')
    .mockReturnValueOnce(r1SyncDeferred.promise)
    .mockRejectedValueOnce(new Error('独立同步网络中断'))
    .mockImplementationOnce(async () => {
      vi.mocked(bugsApi.getBugZentaoPush).mockResolvedValue({
        ...existing, ready: false, activeJob: queued, latestJob: queued,
      })
      return queued
    })

  // Instance 1 submits F2 and leaves before 202 arrives.
  mount()
  expect(await screen.findByText('旧 R1 续同步失败')).toBeInTheDocument()
  await userEvent.click(screen.getByRole('button', { name: '重试推送到禅道' }))
  await waitFor(() => expect(screen.getByRole('button', { name: '确认推送' })).toBeEnabled())
  await userEvent.click(screen.getByRole('combobox', { name: '禅道指派人' }).closest('.ant-select')!)
  await userEvent.click(await screen.findByText('开发甲 (dev)'))
  await userEvent.click(screen.getByRole('button', { name: '确认推送' }))
  await waitFor(() => expect(fields).toHaveBeenCalledOnce())
  cleanup()

  // Instance 2 restores R1 and starts retrying R1 in flight.
  const client2 = mount()
  expect(await screen.findByText('旧 R1 续同步失败')).toBeInTheDocument()
  await userEvent.click(screen.getByRole('button', { name: '重试继续同步' }))
  await waitFor(() => expect(sync).toHaveBeenCalledExactlyOnceWith('b1', { requestId: 'req-r1' }))
  vi.mocked(message.error).mockClear()

  // F2 is observed as unknown, delayed F2 202 lands and R2 is cleared; then R1 fails late.
  vi.mocked(bugsApi.getBugZentaoPush).mockResolvedValue({
    ...existing, activeJob: null, latestJob: unknownF2,
  })
  await client2.invalidateQueries({ queryKey: ['bugZentaoPush', 'b1'] })
  expect(await screen.findByText('版本和指派人修改：结果待核对')).toBeInTheDocument()

  fieldsDeferred.resolve(queuedF2)
  await waitFor(() => expect(readFollowUp('current-owner', 'b1')).toBeNull())
  await waitFor(() => expect(screen.queryByText('旧 R1 续同步失败')).not.toBeInTheDocument())

  r1SyncDeferred.reject(new Error('旧 R1 迟到失败'))
  await new Promise(resolve => setTimeout(resolve, 0))
  expect(message.error).not.toHaveBeenCalled()

  // Independent content sync via push modal must use a fresh key (NOT req-r1) and reuse that new key on retry.
  await userEvent.click(screen.getByRole('button', { name: '重试推送到禅道' }))
  await waitFor(() => expect(screen.getByRole('button', { name: '确认推送' })).toBeEnabled())
  await userEvent.click(screen.getByRole('button', { name: '确认推送' }))
  await waitFor(() => expect(sync).toHaveBeenCalledTimes(2))
  const independentKey = sync.mock.calls[1][1].requestId
  expect(independentKey).toBeTruthy()
  expect(independentKey).not.toBe('req-r1')

  await waitFor(() => expect(message.error).toHaveBeenCalledWith('独立同步网络中断'))
  await waitFor(() => expect(screen.getByRole('button', { name: '确认推送' })).toBeEnabled())
  await userEvent.click(screen.getByRole('button', { name: '确认推送' }))
  await waitFor(() => expect(sync).toHaveBeenCalledTimes(3))
  expect(sync.mock.calls[2]).toEqual(['b1', { requestId: independentKey }])
})
