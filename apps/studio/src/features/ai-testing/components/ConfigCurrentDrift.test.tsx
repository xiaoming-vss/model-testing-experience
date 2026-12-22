import { QueryClient, QueryClientProvider, focusManager } from '@tanstack/react-query'
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, expect, it, vi } from 'vitest'
import { PaneActiveContext } from '@/shared/ui/paneActivity'
import { TestThemeProvider } from '@/test/TestThemeProvider'
import { ConfigExtractionRecovery } from './ApiMatchExtractionWorkspace'
import { CandidateStageWorkspace } from './CandidateStageWorkspace'

vi.mock('@/domain/projects/hooks/useProjectAccess', () => ({ useProjectAccess: () => ({ can: () => true }) }))
vi.mock('@/shared/utils/toast', () => ({ notify: { success: vi.fn(), error: vi.fn() } }))

const api = '/v1/requirements/req/generation/api/stages'
const stage = { stage: 'interface_extract', label: '接口配置提取', order: 0, state: 'draft', upstreamStages: [] } as const
const reply = (data: unknown, status = 200) => Response.json({ code: status === 200 ? 0 : status, data }, { status })
const clients: QueryClient[] = []
const portals: HTMLElement[] = []

function continuation(version: string) {
  return { candidateId: `config-${version}`, snapshotId: `snapshot-${version}`, contentToken: `token-${version}`, attemptId: `extract-${version}` }
}

function mockRequests({ successful = true, legacy = false } = {}) {
  let serverVersion = 'a'
  let currentRead: Promise<void> | undefined
  let attemptReads = 0
  const dispatched: string[] = []
  const posts: Record<string, unknown>[] = []
  const receipts = (version: string) => {
    const { attemptId, candidateId, snapshotId } = continuation(version)
    return { attemptId, status: 'success', candidateId: `result-${version}`, confirmationId: null, errorMessage: '',
      interfaceConfigRef: { candidateId, snapshotId } }
  }
  const fetcher = vi.fn(async (input: string, init?: RequestInit) => {
    const url = new URL(input, 'http://localhost')
    const path = url.pathname
    if (path === `${api}/interface_config/current`) {
      await currentRead
      const adopted = continuation(serverVersion)
      return reply({ candidateId: legacy ? null : adopted.candidateId, currentToken: adopted.contentToken })
    }
    if (path === `${api}/interface_config/continuation`) {
      const version = url.searchParams.get('candidateId')?.slice(-1) ?? serverVersion
      return reply({ continuation: successful ? continuation(version) : null })
    }
    if (path.startsWith(`${api}/interface_extract/attempts/`)) { attemptReads++; return reply(receipts(path.slice(-1))) }
    if (path === `${api}/interface_extract/current`) return reply({ candidateId: null, currentToken: 'extract-slot', active: false })
    if (path === `${api}/interface_extract/candidates`) return reply({ items: [], total: 0 })
    if (path.startsWith(`${api}/interface_extract/candidates/result-`)) {
      const version = path.slice(-1)
      return reply({ candidateId: `result-${version}`, currentAttemptId: `extract-${version}`, candidateToken: `result-token-${version}`,
        disposition: 'available', generationMode: 'current', content: JSON.stringify({ [`接口 ${version.toUpperCase()}`]: { method: 'GET', path: `/${version}` } }),
        format: 'json', createdAt: '2026-12-07T00:00:00Z', isCurrent: false })
    }
    if (path === `${api}/interface_extract/candidate-run`) {
      const body = JSON.parse(String(init?.body))
      posts.push(body)
      const token = body.requiredCurrentSource?.expectedCurrentToken
      // The control plane validates an explicit required current source under lock.
      if (token && token !== continuation(serverVersion).contentToken) return reply({ reason: 'concurrent_change' }, 400)
      dispatched.push(legacy ? 'manual' : serverVersion)
      return reply({ requestId: body.requestId, attemptId: 'ordinary-generation', replayed: false })
    }
    if (path === '/v1/projects/project/integrations/llm/connections') {
      return reply({ items: [{ connectionId: 'model', name: '模型 A', modelId: 'gpt-4o', status: 'active' }] })
    }
    if (path.endsWith('/generation')) return reply({ chains: [] })
    throw Error(`Unexpected request ${input}`)
  })
  vi.stubGlobal('fetch', fetcher)
  return { dispatched, posts, attemptReads: () => attemptReads,
    adoptB: () => { serverVersion = 'b' }, holdCurrentRead: (read: Promise<void>) => { currentRead = read } }
}

function mount() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false } } })
  clients.push(client)
  const side = document.body.appendChild(document.createElement('div'))
  const dock = document.body.appendChild(document.createElement('div'))
  portals.push(side, dock)
  const chooseConnection = vi.fn(async () => ({ connectionId: 'model', instruction: '' }))
  const props = { open: true, projectId: 'project', requirementId: 'req', onClose: () => undefined,
    inspectorContainer: side, inspectorActionContainer: dock }
  const view = (active: boolean) => <TestThemeProvider><QueryClientProvider client={client}><MemoryRouter>
    <PaneActiveContext.Provider value={active}><ConfigExtractionRecovery {...props} chooseConnection={chooseConnection} actorId="actor"
      fallback={guard => <CandidateStageWorkspace {...props} kind="api" stage={{ ...stage, upstreamStages: [] }} runSourceGuard={guard} />} />
    </PaneActiveContext.Provider>
  </MemoryRouter></QueryClientProvider></TestThemeProvider>
  const result = render(view(true))
  return { showPane: (active: boolean) => result.rerender(view(active)) }
}

afterEach(() => {
  cleanup()
  clients.splice(0).forEach(client => client.clear())
  portals.splice(0).forEach(portal => portal.remove())
  focusManager.setFocused(undefined)
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

const generate = async () => {
  const button = await screen.findByRole('button', { name: /^(生成新版本|另生成版本)$/ })
  await waitFor(() => expect(button).toBeEnabled())
  return button
}

it.each(['window focus', 'document visibility', 'Studio pane visibility'])('refreshes default current and verifies the exact new attempt on %s', async event => {
  const server = mockRequests()
  const view = mount()
  expect(await screen.findByRole('heading', { name: '接口 A' })).toBeVisible()
  if (event === 'Studio pane visibility') view.showPane(false)
  server.adoptB()
  if (event === 'window focus') act(() => { window.dispatchEvent(new Event('focus')) })
  if (event === 'document visibility') act(() => { window.dispatchEvent(new Event('visibilitychange')) })
  if (event === 'Studio pane visibility') view.showPane(true)
  expect(await screen.findByRole('heading', { name: '接口 B' })).toBeVisible()
  expect(screen.getByText('当前采用的接口配置 config-b')).toBeVisible()
  expect(server.attemptReads()).toBeGreaterThanOrEqual(2)
  expect(server.posts).toEqual([])
})

const confirmRun = async () => {
  const ok = await screen.findByRole('button', { name: '开始生成' })
  await waitFor(() => expect(ok).toBeEnabled())
  fireEvent.click(ok)
}

it('keeps the observed A token on an immediate click and waits for an explicit B generation', async () => {
  const server = mockRequests()
  mount()
  expect(await screen.findByRole('heading', { name: '接口 A' })).toBeVisible()
  const buttonA = await generate()
  let release!: () => void
  server.holdCurrentRead(new Promise<void>(resolve => { release = resolve }))
  server.adoptB()
  act(() => { window.dispatchEvent(new Event('focus')); fireEvent.click(buttonA) })
  await confirmRun()
  await waitFor(() => expect(server.posts).toHaveLength(1))
  expect(server.posts[0]).toMatchObject({ generationMode: 'current', requiredCurrentSource: {
    chainKind: 'api', stage: 'interface_config', sourceKind: 'current', expectedCurrentToken: 'token-a',
  } })
  expect(server.posts[0]).not.toHaveProperty('continuationRetry')
  expect(server.dispatched).toEqual([])
  expect(await screen.findByText('上次生成使用的接口配置已变化，请核对当前版本后重新开始生成。')).toBeVisible()
  await act(async () => { release() })
  expect(await screen.findByRole('heading', { name: '接口 B' })).toBeVisible()
  expect(screen.getByText('当前采用的接口配置 config-b')).toBeVisible()
  expect(server.posts).toHaveLength(1)
  fireEvent.click(await generate())
  await confirmRun()
  await waitFor(() => expect(server.dispatched).toEqual(['b']))
  expect(server.posts[1]).toMatchObject({ requiredCurrentSource: { expectedCurrentToken: 'token-b' } })
  expect(server.posts[1]).not.toHaveProperty('continuationRetry')
})

it('retains the clicked A token if B becomes current while the model picker is open', async () => {
  const server = mockRequests()
  mount()
  expect(await screen.findByRole('heading', { name: '接口 A' })).toBeVisible()
  fireEvent.click(await generate())
  const ok = await screen.findByRole('button', { name: '开始生成' })
  await waitFor(() => expect(ok).toBeEnabled())
  server.adoptB()
  act(() => { window.dispatchEvent(new Event('focus')) })
  expect(await screen.findByRole('heading', { name: '接口 B' })).toBeVisible()
  fireEvent.click(ok)
  expect(await screen.findByText('上次生成使用的接口配置已变化，请核对当前版本后重新开始生成。')).toBeVisible()
  expect(server.posts).toHaveLength(1)
  expect(server.posts[0]).toMatchObject({ requiredCurrentSource: { expectedCurrentToken: 'token-a' } })
  expect(server.posts[0]).not.toHaveProperty('continuationRetry')
  expect(server.dispatched).toEqual([])
})

it.each([true, false])('ordinary generation before an extraction keeps the correct source when manual=%s', async legacy => {
  const server = mockRequests({ successful: false, legacy })
  mount()
  fireEvent.click(await generate())
  await confirmRun()
  await waitFor(() => expect(server.posts).toHaveLength(1))
  expect(server.dispatched).toEqual([legacy ? 'manual' : 'a'])
  if (legacy) expect(server.posts[0]).not.toHaveProperty('requiredCurrentSource')
  else expect(server.posts[0]).toMatchObject({ requiredCurrentSource: { expectedCurrentToken: 'token-a' } })
  expect(server.posts[0]).not.toHaveProperty('continuationRetry')
})
