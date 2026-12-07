import { act, renderHook } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import * as crypto from '@/shared/utils/crypto'
import { useVerifiedApiCandidateSources } from './useVerifiedApiCandidateSources'

it('待验、无摘要、错误与落后校验期间都不借用已验证来源', async () => {
  let finishOld!: (value: string) => void
  const slow = new Promise<string>((resolve) => { finishOld = resolve })
  const digest = vi.spyOn(crypto, 'sha256Hex')
    .mockReturnValueOnce(slow)
    .mockResolvedValueOnce('current-digest')
    .mockResolvedValueOnce('current-digest')
    .mockRejectedValueOnce(new Error('digest unavailable'))
  try {
    const old = { contentHash: 'sha256:old-digest', cases: [], coverageGaps: [] }
    const current = { ...old, contentHash: 'sha256:current-digest' }
    const bad = { ...old, contentHash: 'sha256:bad-digest' }
    const { result, rerender } = renderHook(({ content, sources }) => useVerifiedApiCandidateSources(content, sources),
      { initialProps: { content: 'old', sources: old as typeof old | undefined } })
    expect(result.current).toBeUndefined()
    await act(async () => { rerender({ content: 'new', sources: current }) })
    expect(result.current).toBe(current)
    await act(async () => { finishOld('old-digest') })
    expect(result.current).toBe(current)
    await act(async () => { rerender({ content: 'new', sources: bad }) })
    expect(result.current).toBeUndefined()
    await act(async () => { rerender({ content: 'changed', sources: current }) })
    expect(result.current).toBeUndefined()
    rerender({ content: 'new', sources: undefined })
    expect(result.current).toBeUndefined()
  } finally {
    digest.mockRestore()
  }
})
