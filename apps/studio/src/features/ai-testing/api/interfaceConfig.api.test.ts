import { afterEach, expect, it, vi } from 'vitest'
import { interfaceConfigApi } from './interfaceConfig.api'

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
    observed: { candidateId: 'config-a', snapshotId: 'snapshot-a', contentToken: 'current-a', attemptId } })
  const [path, init] = fetch.mock.calls[0] as unknown as [string, RequestInit]
  expect(path).toBe('/v1/requirements/requirement-a/generation/api/stages/interface_extract/candidate-run')
  expect(JSON.parse(String(init.body))).toEqual({
    requestId: 'request', connectionId: 'model',
    requiredCurrentSource: { chainKind: 'api', stage: 'interface_config', sourceKind: 'current', expectedCurrentToken: 'current-a' },
    continuationRetry: { expectedAttemptId: attemptId },
  })
})

function response(data: unknown) {
  return Promise.resolve(new Response(JSON.stringify({ code: 0, message: '', data })))
}
