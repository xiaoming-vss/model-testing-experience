import { afterEach, expect, it, vi } from 'vitest'
import { interfaceConfigApi } from './interfaceConfig.api'

afterEach(() => vi.unstubAllGlobals())

it('accepts the precise unified extraction attempt and rejects legacy or unrelated configuration references', async () => {
  const target = { attemptId: 'extract-a', confirmationId: null, configCandidateId: 'configuration-a', currentToken: 'current-a' } as const
  const same = { attemptId: 'extract-a', status: 'pending', candidateId: null, confirmationId: null,
    errorMessage: '', interfaceConfigRef: { candidateId: 'configuration-a' } }
  const fetch = vi.fn().mockImplementationOnce(() => response(same))
    .mockImplementationOnce(() => response({ ...same, confirmationId: 'historical-confirmation' }))
    .mockImplementationOnce(() => response({ ...same, interfaceConfigRef: { candidateId: 'configuration-b' } }))
  vi.stubGlobal('fetch', fetch)
  await expect(interfaceConfigApi.extraction('requirement-a', target, new AbortController().signal)).resolves.toMatchObject({ attemptId: 'extract-a' })
  expect(fetch).toHaveBeenCalledWith('/v1/requirements/requirement-a/generation/api/stages/interface_extract/attempts/extract-a', expect.anything())
  await expect(interfaceConfigApi.extraction('requirement-a', target, new AbortController().signal)).rejects.toThrow()
  await expect(interfaceConfigApi.extraction('requirement-a', target, new AbortController().signal)).rejects.toThrow()
})

it('passes the exact adopted slot token when retrying only the extraction', async () => {
  const fetch = vi.fn(async () => response({ requestId: 'request', attemptId: 'extract-retry', replayed: false }))
  vi.stubGlobal('fetch', fetch)
  await interfaceConfigApi.continueExtraction('requirement-a', { requestId: 'request', connectionId: 'model', currentToken: 'current-a' })
  const [path, init] = fetch.mock.calls[0] as unknown as [string, RequestInit]
  expect(path).toBe('/v1/requirements/requirement-a/generation/api/stages/interface_extract/candidate-run')
  expect(JSON.parse(String(init.body))).toEqual({
    requestId: 'request', connectionId: 'model',
    requiredCurrentSource: { chainKind: 'api', stage: 'interface_config', sourceKind: 'current', expectedCurrentToken: 'current-a' },
  })
})

function response(data: unknown) {
  return Promise.resolve(new Response(JSON.stringify({ code: 0, message: '', data })))
}
