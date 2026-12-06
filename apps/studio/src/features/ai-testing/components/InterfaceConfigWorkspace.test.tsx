import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import type { InterfaceConfigCandidate, InterfaceConfigCurrent, InterfaceConfigItem } from '../api/interfaceConfig.api'
import { InterfaceConfigWorkspace } from './InterfaceConfigWorkspace'

vi.mock('@/domain/projects/hooks/useProjectAccess', () => ({ useProjectAccess: () => ({ can: () => true }) }))
vi.mock('./ApiInterfaceSelector', () => ({
  ApiInterfaceSelector: ({ onChange }: { onChange: (ids: string[]) => void }) => <button onClick={() => onChange(['b'])}>选择订单明细</button>,
}))

const row: InterfaceConfigItem = {
  interfaceId: 'a', name: '退货申请', method: 'GET', path: '/returns',
  source: 'automatic', availability: 'available',
}
const manual: InterfaceConfigItem = { ...row, interfaceId: 'b', name: '订单明细', source: 'manual' }

function listing(items: InterfaceConfigItem[]) {
  return { schemaVersion: 'api_interface_config/1.0' as const, items, interfaceIds: items.map(item => item.interfaceId) }
}

function makeCandidate(items = [row]): InterfaceConfigCandidate {
  return {
    candidateId: 'version-2', snapshotId: 'snapshot', candidateToken: 'candidate-token', currentAttemptId: 'candidate-attempt',
    derivedFromCandidateId: null, disposition: 'available', generationMode: 'current', frozenAt: null,
    createdBy: 'user', createdAt: '', isCurrent: false, content: '{}', format: 'json', editable: true, interfaceConfig: listing(items),
  }
}

let slot: InterfaceConfigCurrent
let candidate: InterfaceConfigCandidate | null
let attempt: object | null
let failEdit: boolean
let failTransport: boolean
let calls: { path: string; method: string; body: Record<string, unknown> }[]
const onOpenExtraction = vi.fn()
const prefix = '/v1/requirements/req/generation/api/stages/interface_config'
const chooseConnection = vi.fn(async () => 'model')
const ok = (data: unknown, status = 200) => new Response(JSON.stringify({ code: status >= 400 ? status : 0, message: 'test', data }), { status })

beforeEach(() => {
  slot = { stage: 'interface_config', currentToken: 'slot-token', candidateId: null, content: null, format: null, invalidatedAt: null,
    invalidatedReason: null, active: false, capabilities: { unifiedEnabled: true, matchEnabled: true } }
  candidate = null; attempt = null; failEdit = false; failTransport = false; calls = []
  vi.stubGlobal('fetch', vi.fn(async (input: string, init: RequestInit = {}) => {
    const method = init.method ?? 'GET'
    const path = input.replace(prefix, '')
    const body = init.body ? JSON.parse(String(init.body)) as Record<string, unknown> : {}
    calls.push({ path, body, method })
    if (path === '/current') return ok(slot)
    if (path.startsWith('/candidates?')) return ok({ items: candidate ? [{ ...candidate, interfaceCount: candidate.interfaceConfig.items.length }] : [], total: candidate ? 1 : 0 })
    if (path.startsWith('/attempts/')) return ok({ attempt })
    if (path === '/candidate-run') {
      if (failTransport) { failTransport = false; throw new TypeError('fetch failed') }
      candidate = makeCandidate()
      attempt = { attemptId: 'run-2', status: 'succeeded', candidateId: candidate.candidateId }
      return ok({ requestId: body.requestId, attemptId: 'run-2', status: 'queued', replayed: false }, 202)
    }
    if (path === '/candidates/version-2' && method === 'PATCH') {
      if (failEdit) {
        failEdit = false
        candidate = { ...makeCandidate(), candidateToken: 'new-token' }
        return ok({ reason: 'concurrent_change' }, 409)
      }
      candidate = makeCandidate(body.removeInterfaceIds ? [manual] : [row, manual])
      return ok({ candidate, replayed: false })
    }
    if (path === '/candidates/version-2') return ok(candidate)
    if (path === '/candidates' && method === 'POST') {
      candidate = makeCandidate([row, manual])
      return ok({ candidate, replayed: false }, 201)
    }
    if (path === '/adoption/check') return ok({ canAdopt: true, blockingSources: [] })
    if (path === '/adoption') {
      slot = { ...slot, candidateId: 'version-2', currentToken: 'adopted', interfaceConfig: candidate?.interfaceConfig }
      return ok({ requestId: body.requestId, candidateId: 'version-2', contentToken: 'adopted', replayed: false,
        continuationAttemptId: body.continueAfter ? 'extract-attempt' : null })
    }
    throw new Error(`Unexpected request ${method} ${input}`)
  }))
})

afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.clearAllMocks() })

function mount(client = new QueryClient({ defaultOptions: { queries: { retry: false } } })) {
  const body = document.createElement('div'); const footer = document.createElement('div')
  document.body.append(body, footer)
  const result = render(<QueryClientProvider client={client}>
    <InterfaceConfigWorkspace open projectId="project" requirementId="req" actorId="actor" onClose={() => undefined}
      chooseConnection={chooseConnection} onOpenExtraction={onOpenExtraction} inspectorContainer={body} inspectorActionContainer={footer} />
  </QueryClientProvider>)
  return { client, close: () => { result.unmount(); body.remove(); footer.remove() } }
}

const click = (name: string) => fireEvent.click(screen.getByRole('button', { name }))
const writes = (path: string) => calls.filter(call => call.path === path && call.method !== 'GET')

it('generates one candidate, preserves the current list, and only runs extraction after explicit adoption and continuation', async () => {
  slot.legacySeed = { kind: 'manual_task', taskId: 'legacy-task', seedToken: 'legacy-token', interfaceCount: 1, interfaceConfig: listing([manual]) }
  const { close } = mount()
  await screen.findByText('历史选择')
  click('开始生成')
  const tile = await screen.findByRole('button', { name: /候选 version-/ })
  expect(writes('/candidate-run')[0].body).toMatchObject({ base: { kind: 'legacy', legacySource: { kind: 'manual_task', taskId: 'legacy-task', expectedSeedToken: 'legacy-token' } } })
  expect(screen.getByText('历史选择')).toBeVisible()
  expect(writes('/adoption')).toHaveLength(0)
  fireEvent.click(tile)
  await screen.findByText('退货申请')
  click('从接口库添加')
  click('选择订单明细')
  click('加入清单')
  await screen.findByText('订单明细')
  click('移除 退货申请')
  await waitFor(() => expect(screen.queryByText('退货申请')).not.toBeInTheDocument())
  click('更多操作')
  fireEvent.click(await screen.findByRole('menuitem', { name: '采用并生成下一阶段' }))
  await waitFor(() => expect(onOpenExtraction).toHaveBeenCalledWith({ attemptId: 'extract-attempt', confirmationId: null, configCandidateId: 'version-2', currentToken: 'adopted' }))
  expect(writes('/adoption')[0].body).toMatchObject({ continueAfter: true, expectedCurrentToken: 'slot-token', connectionId: 'model' })
  expect(await screen.findByText('已采用，已排队提取')).toBeVisible()
  close()
})

it('reopens the last failed run, retries that attempt, and reuses an unconfirmed transport command', async () => {
  attempt = { attemptId: 'failed', status: 'failed', errorMessage: '匹配服务暂不可用' }
  failTransport = true
  const first = mount()
  await screen.findByText('匹配服务暂不可用')
  click('重试')
  await screen.findByText('上次请求的结果尚未确认')
  const original = writes('/candidate-run')[0].body
  expect(original).toMatchObject({ retryAttemptId: 'failed', connectionId: 'model' })
  first.close()
  const second = mount(first.client)
  click('重试上次请求')
  await screen.findByRole('button', { name: /候选 version-/ })
  expect(writes('/candidate-run')[1].body).toEqual(original)
  expect(writes('/adoption')).toHaveLength(0)
  second.close()
})

it('refreshes a conflicting edit and keeps the staged additions for an explicit retry', async () => {
  candidate = makeCandidate()
  failEdit = true
  const { close } = mount()
  fireEvent.click(await screen.findByRole('button', { name: /候选 version-/ }))
  await screen.findByText('退货申请')
  click('从接口库添加')
  click('选择订单明细')
  click('加入清单')
  await screen.findByText('配置已被更新。已刷新最新版本，请复核后重试。')
  click('加入清单')
  await screen.findByText('订单明细')
  const [first, second] = writes('/candidates/version-2')
  expect(first.body).toMatchObject({ expectedCandidateToken: 'candidate-token', addInterfaceIds: ['b'] })
  expect(second.body).toMatchObject({ expectedCandidateToken: 'new-token', addInterfaceIds: ['b'] })
  expect(second.body.requestId).not.toEqual(first.body.requestId)
  close()
})

it('shows an adopted configuration when mutation capabilities are disabled', async () => {
  slot = { ...slot, candidateId: 'adopted-v1', capabilities: { unifiedEnabled: false, matchEnabled: false }, interfaceConfig: listing([manual]) }
  const { close } = mount()
  expect(await screen.findByText('订单明细')).toBeVisible()
  const actions = within(screen.getByRole('region', { name: '阶段操作' }))
  expect(actions.queryByRole('button')).not.toBeInTheDocument()
  close()
})

it('allows manual startup with matching unavailable and adopts without requesting a model or extracting', async () => {
  slot.capabilities = { unifiedEnabled: true, matchEnabled: false }
  const { close } = mount()
  await screen.findByRole('button', { name: '从接口库添加' })
  click('从接口库添加')
  click('选择订单明细')
  click('加入清单')
  await screen.findByText('订单明细')
  click('采用')
  expect(await screen.findByText('已采用')).toBeVisible()
  expect(writes('/candidates')[0].body).toMatchObject({ addInterfaceIds: ['b'] })
  expect(writes('/adoption')[0].body).not.toHaveProperty('continueAfter')
  expect(onOpenExtraction).not.toHaveBeenCalled()
  expect(chooseConnection).not.toHaveBeenCalled()
  close()
})
