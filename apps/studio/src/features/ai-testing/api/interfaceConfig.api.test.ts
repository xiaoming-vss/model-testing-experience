import { afterEach, expect, it, vi } from 'vitest'
import { configLegacySource, interfaceConfigApi } from './interfaceConfig.api'

afterEach(() => vi.unstubAllGlobals())

it('accepts the precise unified extraction attempt and rejects legacy or unrelated configuration references', async () => {
  const target = { attemptId: 'extract-a', confirmationId: null, configCandidateId: 'configuration-a', configSnapshotId: 'snapshot-a', currentToken: 'current-a' } as const
  const same = { attemptId: 'extract-a', status: 'pending', candidateId: null, confirmationId: null,
    errorMessage: '', interfaceConfigRef: { candidateId: 'configuration-a', snapshotId: 'snapshot-a' } }
  const fetch = vi.fn().mockImplementationOnce(() => response(same))
    .mockImplementationOnce(() => response({ ...same, confirmationId: 'historical-confirmation' }))
    .mockImplementationOnce(() => response({ ...same, interfaceConfigRef: { ...same.interfaceConfigRef, candidateId: 'configuration-b' } }))
    .mockImplementationOnce(() => response({ ...same, interfaceConfigRef: { ...same.interfaceConfigRef, snapshotId: 'snapshot-b' } }))
  vi.stubGlobal('fetch', fetch)
  await expect(interfaceConfigApi.extraction('requirement-a', target, new AbortController().signal)).resolves.toMatchObject({ attemptId: 'extract-a' })
  expect(fetch).toHaveBeenCalledWith('/v1/requirements/requirement-a/generation/api/stages/interface_extract/attempts/extract-a', expect.anything())
  await expect(interfaceConfigApi.extraction('requirement-a', target, new AbortController().signal)).rejects.toThrow()
  await expect(interfaceConfigApi.extraction('requirement-a', target, new AbortController().signal)).rejects.toThrow()
  await expect(interfaceConfigApi.extraction('requirement-a', target, new AbortController().signal)).rejects.toThrow()
})

it('reads a continuation by both adoption identifiers and rejects a receipt for another adoption', async () => {
  const identity = { candidateId: 'config/a', contentToken: 'token+a' }
  const exact = { ...identity, snapshotId: 'snapshot-a', attemptId: null, errorCode: 'continuation_not_queued' }
  const fetch = vi.fn().mockImplementationOnce(() => response({ continuation: null }))
    .mockImplementationOnce(() => response({ continuation: exact }))
    .mockImplementationOnce(() => response({ continuation: { ...exact, contentToken: 'token-b' } }))
  vi.stubGlobal('fetch', fetch)
  await expect(interfaceConfigApi.continuation('req')).resolves.toBeNull()
  await expect(interfaceConfigApi.continuation('req', identity)).resolves.toEqual(exact)
  await expect(interfaceConfigApi.continuation('req', identity)).rejects.toThrow()
  const path = '/v1/requirements/req/generation/api/stages/interface_config/continuation'
  expect(fetch.mock.calls.map(([url]) => url)).toEqual([path, `${path}?candidateId=config%2Fa&contentToken=token%2Ba`, `${path}?candidateId=config%2Fa&contentToken=token%2Ba`])
})

it.each([null, 'extract-failed'])('passes the exact adopted slot token and observed attempt %s when retrying extraction', async attemptId => {
  const fetch = vi.fn(async () => response({ requestId: 'request', attemptId: 'extract-retry', replayed: false }))
  vi.stubGlobal('fetch', fetch)
  await interfaceConfigApi.continueExtraction('requirement-a', { requestId: 'request', connectionId: 'model',
    instruction: attemptId ? '重新检查登录' : undefined,
    observed: { candidateId: 'config-a', snapshotId: 'snapshot-a', contentToken: 'current-a', attemptId } })
  const [path, init] = fetch.mock.calls[0] as unknown as [string, RequestInit]
  expect(path).toBe('/v1/requirements/requirement-a/generation/api/stages/interface_extract/candidate-run')
  expect(JSON.parse(String(init.body))).toEqual({
    requestId: 'request', connectionId: 'model',
    ...(attemptId ? { instruction: '重新检查登录' } : {}),
    requiredCurrentSource: { chainKind: 'api', stage: 'interface_config', sourceKind: 'current', expectedCurrentToken: 'current-a' },
    continuationRetry: { expectedAttemptId: attemptId },
  })
})

it('paginates legacy sources and builds exact manual_task / confirmed_match copy payloads', async () => {
  const payload = {
    items: [
      { kind: 'manual_task', taskId: 'task-1', confirmationId: null, seedToken: 'tok-m', interfaceCount: 2 },
      { kind: 'confirmed_match', taskId: 'task-2', confirmationId: 'cf-2', seedToken: 'tok-c', interfaceCount: 3 },
    ],
    total: 25,
    page: 2,
    pageSize: 20,
  }
  const fetch = vi.fn(async () => response(payload))
  vi.stubGlobal('fetch', fetch)
  await expect(interfaceConfigApi.legacySources('req/1', 2, 20)).resolves.toEqual(payload)
  expect(fetch).toHaveBeenCalledWith(
    '/v1/requirements/req%2F1/generation/api/stages/interface_config/legacy-sources?page=2&pageSize=20',
    expect.anything(),
  )
  expect(configLegacySource(payload.items[0] as never)).toEqual({
    kind: 'manual_task',
    taskId: 'task-1',
    expectedSeedToken: 'tok-m',
  })
  expect(configLegacySource(payload.items[1] as never)).toEqual({
    kind: 'confirmed_match',
    confirmationId: 'cf-2',
    expectedSeedToken: 'tok-c',
  })
  expect(() => configLegacySource({ kind: 'confirmed_match', taskId: 'task-2', confirmationId: null, seedToken: 'tok-c', interfaceCount: 1 }))
    .toThrow('缺少历史确认标识')
})

it('sends explicit empty interfaceIds or legacySource when creating a unified candidate', async () => {
  const fetch = vi.fn(async () => response({ candidateId: 'cand-1', candidateToken: 'tok', snapshotId: 'snap', currentAttemptId: 'att', replayed: false }))
  vi.stubGlobal('fetch', fetch)
  await interfaceConfigApi.create('req-1', { requestId: 'r1', interfaceIds: [] })
  await interfaceConfigApi.create('req-1', {
    requestId: 'r2',
    legacySource: { kind: 'confirmed_match', confirmationId: 'cf-2', expectedSeedToken: 'tok-c' },
  })
  expect(JSON.parse(String((fetch.mock.calls[0] as unknown as [string, RequestInit])[1].body))).toEqual({
    requestId: 'r1',
    interfaceIds: [],
  })
  expect(JSON.parse(String((fetch.mock.calls[1] as unknown as [string, RequestInit])[1].body))).toEqual({
    requestId: 'r2',
    legacySource: { kind: 'confirmed_match', confirmationId: 'cf-2', expectedSeedToken: 'tok-c' },
  })
})

it('validates candidate-run 202 receipt requestId and attemptId and enforces exact attemptId on attempt reads', async () => {
  const fetch = vi.fn()
    .mockImplementationOnce(() => response({ requestId: 'req-ok', attemptId: 'att-1', status: 'queued', replayed: false }))
    .mockImplementationOnce(() => response({ requestId: 'req-wrong', attemptId: 'att-1', status: 'queued', replayed: false }))
    .mockImplementationOnce(() => response({ requestId: 'req-empty', attemptId: '   ', status: 'queued', replayed: false }))
    .mockImplementationOnce(() => response({ attempt: { attemptId: 'att-1', status: 'running' } }))
    .mockImplementationOnce(() => response({ attempt: { attemptId: 'att-other', status: 'running' } }))
  vi.stubGlobal('fetch', fetch)

  await expect(interfaceConfigApi.run('req-1', { requestId: 'req-ok', connectionId: 'llm-1' }))
    .resolves.toMatchObject({ requestId: 'req-ok', attemptId: 'att-1', status: 'queued' })
  await expect(interfaceConfigApi.run('req-1', { requestId: 'req-expected', connectionId: 'llm-1' })).rejects.toThrow()
  await expect(interfaceConfigApi.run('req-1', { requestId: 'req-empty', connectionId: 'llm-1' })).rejects.toThrow()
  await expect(interfaceConfigApi.attempt('req-1', 'att-1')).resolves.toEqual({ attempt: { attemptId: 'att-1', status: 'running' } })
  await expect(interfaceConfigApi.attempt('req-1', 'att-1')).rejects.toThrow('尝试标识不匹配')
})

function response(data: unknown) {
  return Promise.resolve(new Response(JSON.stringify({ code: 0, message: '', data })))
}
