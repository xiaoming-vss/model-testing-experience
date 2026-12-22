import { MemoryRouter } from 'react-router-dom'
import { useStageRunPrompt } from './StageRunModal'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { PaneActiveContext } from '@/shared/ui/paneActivity'
import { generationCandidatesApi } from '../api/generationCandidates.api'
import type { ConfigContinuation, ConfigExtractionTarget } from '../api/interfaceConfig.api'
import { configExtractionSelection } from '../utils/configExtractionSelection'
import { ApiMatchExtractionWorkspace, ConfigExtractionRecovery } from './ApiMatchExtractionWorkspace'

vi.mock('./CandidateStageWorkspace', () => ({
  CandidateStageWorkspace: ({ initialCandidateId }: { initialCandidateId: string }) => <div>提取候选 {initialCandidateId}
    <button type="button">开始生成</button><button type="button">编辑</button><button type="button">采用</button>
  </div>,
}))
vi.mock('@/domain/projects/hooks/useProjectAccess', () => ({ useProjectAccess: () => ({ can: () => true }) }))

const url = '/v1/requirements/req/generation/api/stages/interface_extract/attempts/extract-1'
const target: ConfigExtractionTarget = { attemptId: 'extract-1', confirmationId: null,
  configCandidateId: 'config-1', configSnapshotId: 'snapshot-1', currentToken: 'token-1' }
const queued = { attemptId: target.attemptId, confirmationId: null, status: 'pending', candidateId: null, errorMessage: '',
  interfaceConfigRef: { candidateId: target.configCandidateId, snapshotId: target.configSnapshotId } }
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
  window.sessionStorage.clear()
})

const api = '/v1/requirements/req/generation/api/stages'
const adoptedA: ConfigContinuation = { candidateId: 'config-a', snapshotId: 'snapshot-a', contentToken: 'token-a', attemptId: 'extract-a' }
const adoptedB: ConfigContinuation = { candidateId: 'config-b', snapshotId: 'snapshot-b', contentToken: 'token-b', attemptId: 'extract-b' }

function mountRecovery(actorId = 'actor') {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const side = document.createElement('div'); const dock = document.createElement('div')
  document.body.append(side, dock)
  clients.push(client)
  const onRetry = vi.fn((target: ConfigExtractionTarget) => configExtractionSelection(actorId, 'project', 'req').remember({
    candidateId: target.configCandidateId, contentToken: target.currentToken,
  }))
  client.setQueryDefaults(['llmConnections'], { staleTime: Infinity })
  client.setQueryData(['llmConnections', 'project', 'select'], [{ connectionId: 'llm', name: '本人模型', status: 'active' }])
  function Host() {
    const runPrompt = useStageRunPrompt('project')
    return <>{runPrompt.dialog}
      <ConfigExtractionRecovery open actorId={actorId}
        projectId="project" requirementId="req" onClose={() => undefined} fallback={() => <p>普通候选工作区</p>}
        inspectorContainer={side} inspectorActionContainer={dock}
        chooseConnection={runPrompt.prompt}
        onRetryConfig={onRetry} />
    </>
  }
  const rendered = render(<QueryClientProvider client={client}><MemoryRouter><Host /></MemoryRouter></QueryClientProvider>)
  return { side, dock, onRetry, close: () => { rendered.unmount(); side.remove(); dock.remove() } }
}

it.each([true, false])('recovers A with writes disabled and attempt already present=%s and follows a replacement from the same adoption', async hasAttempt => {
  let latestA = hasAttempt ? adoptedA : { ...adoptedA, attemptId: null, errorCode: 'continuation_not_queued', errorMessage: '尚未排队' }
  let current = adoptedA
  const commands: unknown[] = []
  fetcher.mockImplementation(async (input, init) => {
    const path = String(input)
    if (path === `${api}/interface_config/current`) return reply({ ...current, currentToken: current.contentToken,
      capabilities: { unifiedEnabled: false, matchEnabled: false } })
    if (path === `${api}/interface_config/continuation?candidateId=config-b&contentToken=token-b`) return reply({ continuation: adoptedB })
    if (path === `${api}/interface_config/continuation?candidateId=config-a&contentToken=token-a`) return reply({ continuation: latestA })
    if (path === `${api}/interface_extract/candidate-run`) {
      commands.push(JSON.parse(String(init?.body)))
      latestA = { ...adoptedA, attemptId: 'extract-a2' }
      if (hasAttempt) return reply({ reason: 'continuation_changed', attemptId: latestA.attemptId }, 409)
      throw new TypeError('response lost after dispatch')
    }
    if (path.startsWith(`${api}/interface_extract/attempts/`)) {
      const attemptId = path.split('/').at(-1)
      const source = attemptId === 'extract-b' ? adoptedB : adoptedA
      return reply({ attemptId, status: 'failed', confirmationId: null, candidateId: null, errorMessage: '提取失败',
        interfaceConfigRef: { candidateId: source.candidateId, snapshotId: source.snapshotId } })
    }
    throw Error(`Unexpected request ${path}`)
  })
  const first = mountRecovery()
  expect(await screen.findByText(hasAttempt ? '本次配置提取未完成' : '已采用，配置提取未启动')).toBeVisible()
  expect(screen.queryByRole('button', { name: '返回流程' })).not.toBeInTheDocument()
  expect(within(first.side).getByText('提取记录')).toBeVisible()
  fireEvent.click(await within(first.dock).findByRole('button', { name: '重试提取' }))
  await screen.findByText('重试接口配置提取')
  expect(commands).toHaveLength(0)
  fireEvent.change(screen.getByLabelText('生成要求（选填）'), { target: { value: '覆盖登录' } })
  fireEvent.click(screen.getByRole('button', { name: '开始提取' }))
  await waitFor(() => expect(first.onRetry).toHaveBeenCalledWith({ attemptId: 'extract-a2', confirmationId: null,
    configCandidateId: 'config-a', configSnapshotId: 'snapshot-a', currentToken: 'token-a' }))
  expect(commands).toEqual([expect.objectContaining({
    instruction: '覆盖登录',
    requiredCurrentSource: { chainKind: 'api', stage: 'interface_config', sourceKind: 'current', expectedCurrentToken: 'token-a' },
    continuationRetry: { expectedAttemptId: hasAttempt ? 'extract-a' : null },
  })])
  expect(fetcher.mock.calls.some(([path]) => path === `${api}/interface_config/continuation?candidateId=config-a&contentToken=token-a`)).toBe(true)
  first.close()

  current = adoptedB
  const reopened = mountRecovery()
  expect(await within(reopened.side).findByText('提取尝试 extract-a2')).toBeVisible()
  expect(screen.queryByRole('button', { name: '重试提取' })).not.toBeInTheDocument()
  expect(screen.queryByText('提取尝试 extract-b')).not.toBeInTheDocument()
  expect(fetcher.mock.calls.some(([path]) => path === `${api}/interface_config/continuation?candidateId=config-a&contentToken=token-a`)).toBe(true)
  fireEvent.click(await within(reopened.dock).findByRole('button', { name: '查看当前版本的提取' }))
  expect(await within(reopened.side).findByText('提取尝试 extract-b')).toBeVisible()
  reopened.close()
  const otherActor = mountRecovery('other-actor')
  expect(await within(otherActor.side).findByText('提取尝试 extract-b')).toBeVisible()
  otherActor.close()
})

it('shows only the exact successful A2 artifact until the user switches to current B', async () => {
  const a2 = { ...adoptedA, attemptId: 'extract-a2' }
  configExtractionSelection('actor', 'project', 'req').remember({ candidateId: a2.candidateId, contentToken: a2.contentToken })
  fetcher.mockImplementation(async input => {
    const path = String(input)
    if (path === `${api}/interface_config/current`) return reply({ ...adoptedB, currentToken: adoptedB.contentToken,
      capabilities: { unifiedEnabled: false, matchEnabled: false } })
    if (path === `${api}/interface_config/continuation?candidateId=config-b&contentToken=token-b`) return reply({ continuation: adoptedB })
    if (path === `${api}/interface_config/continuation?candidateId=config-a&contentToken=token-a`) return reply({ continuation: a2 })
    if (path === `${api}/interface_extract/attempts/extract-a2` || path === `${api}/interface_extract/attempts/extract-b`) {
      const source = path.endsWith('extract-a2') ? a2 : adoptedB
      return reply({ attemptId: source.attemptId, status: 'success', confirmationId: null, candidateId: `result-${source.candidateId}`,
        errorMessage: '', interfaceConfigRef: { candidateId: source.candidateId, snapshotId: source.snapshotId } })
    }
    throw Error(`Unexpected request ${path}`)
  })
  const detail = vi.spyOn(generationCandidatesApi, 'detail').mockImplementation(async (_id, _kind, _stage, candidateId) => ({
    candidateId, currentAttemptId: candidateId.endsWith('-a') ? 'extract-a2' : 'extract-b',
    content: JSON.stringify({ '历史冻结产物 A2': { method: 'GET', path: '/historical-a2' } }),
  } as never))
  const view = mountRecovery()
  expect(await screen.findByRole('heading', { name: '历史冻结产物 A2' })).toBeVisible()
  expect(within(view.side).getByText('提取产物只读')).toBeVisible()
  for (const name of ['开始生成', '编辑', '采用', '重试提取']) expect(screen.queryByRole('button', { name })).not.toBeInTheDocument()
  expect(detail.mock.calls.map(call => call[3])).toEqual(['result-config-a'])
  fireEvent.click(await within(view.dock).findByRole('button', { name: '查看当前版本的提取' }))
  expect(await screen.findByText('提取候选 result-config-b')).toBeVisible()
  expect(screen.getByRole('button', { name: '开始生成' })).toBeVisible()
  expect(screen.queryByRole('heading', { name: '历史冻结产物 A2' })).not.toBeInTheDocument()
  view.close()
})

it('refreshes exact attempt details when a conflict changes the state of the same attempt', async () => {
  let completed = false
  fetcher.mockImplementation(async (input, init) => {
    const path = String(input)
    if (path === `${api}/interface_config/current`) return reply({ ...adoptedA, currentToken: adoptedA.contentToken })
    if (path.startsWith(`${api}/interface_config/continuation`)) {
      return reply({ continuation: { ...adoptedA, errorCode: completed ? '' : 'extraction_failed' } })
    }
    if (path === `${api}/interface_extract/candidate-run`) {
      expect(JSON.parse(String(init?.body)).continuationRetry).toEqual({ expectedAttemptId: 'extract-a' })
      completed = true
      return reply({ reason: 'continuation_changed', attemptId: adoptedA.attemptId }, 409)
    }
    if (path === `${api}/interface_extract/attempts/extract-a`) {
      return reply({ attemptId: 'extract-a', status: completed ? 'success' : 'failed', confirmationId: null,
        candidateId: completed ? 'result-config-a' : null, errorMessage: '',
        interfaceConfigRef: { candidateId: adoptedA.candidateId, snapshotId: adoptedA.snapshotId } })
    }
    throw Error(`Unexpected request ${path}`)
  })
  vi.spyOn(generationCandidatesApi, 'detail').mockResolvedValue({ candidateId: 'result-config-a', currentAttemptId: 'extract-a',
    content: JSON.stringify({ '已完成的同次提取': { method: 'GET', path: '/completed' } }) } as never)
  const view = mountRecovery()
  fireEvent.click(await within(view.dock).findByRole('button', { name: '重试提取' }))
  fireEvent.click(await screen.findByRole('button', { name: '开始提取' }))
  expect(await screen.findByRole('heading', { name: '已完成的同次提取' })).toBeVisible()
  expect(view.onRetry).not.toHaveBeenCalled()
  expect(fetcher.mock.calls.filter(([path]) => path === `${api}/interface_extract/candidate-run`)).toHaveLength(1)
  view.close()
})

it('按尝试定位指定候选，当前已采用或候选分页不参与定位', async () => {
  fetcher.mockImplementation(async request => {
    expect(request).toBe(url)
    return reply({ ...queued, candidateId: 'exact-candidate', status: 'success' })
  })
  const current = vi.spyOn(generationCandidatesApi, 'current')
  const list = vi.spyOn(generationCandidatesApi, 'list')
  const detail = vi.spyOn(generationCandidatesApi, 'detail').mockResolvedValue({
    candidateId: 'exact-candidate', currentAttemptId: target.attemptId,
  } as never)
  mount()
  expect(await screen.findByText('提取候选 exact-candidate')).toBeVisible()
  expect(detail).toHaveBeenCalledWith('req', 'api', 'interface_extract', 'exact-candidate')
  expect(current).not.toHaveBeenCalled()
  expect(list).not.toHaveBeenCalled()
})

it.each([
  [{ ...queued, status: 'failed', errorMessage: '提取执行失败' }, 200, '本次配置提取未完成'],
  [queued, 200, '本次配置提取正在排队'],
  [{ ...queued, status: 'success' }, 200, '此次提取的候选暂不可用'],
  [{ ...queued, confirmationId: 'another-confirmation' }, 200, '无法读取此次配置提取'],
  [{ ...queued, interfaceConfigRef: { ...queued.interfaceConfigRef, snapshotId: 'other-snapshot' } }, 200, '无法读取此次配置提取'],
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
