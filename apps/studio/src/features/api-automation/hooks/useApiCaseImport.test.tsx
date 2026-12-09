import { QueryClient, QueryClientProvider, onlineManager } from '@tanstack/react-query'
import { act, renderHook, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/services/api'
import { message } from '@/shared/utils/feedback'
import { useApiCaseImport } from './useApiCaseImport'

vi.mock('@/shared/utils/feedback', () => ({
  message: { success: vi.fn(), warning: vi.fn(), error: vi.fn() },
}))

afterEach(() => {
  onlineManager.setOnline(true)
  vi.restoreAllMocks()
  vi.clearAllMocks()
})

describe('useApiCaseImport', () => {
  it('uploads offline-queued YAML to the original collection and invalidates only that collection on late receipt', async () => {
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    })
    const invalidateSpy = vi.spyOn(client, 'invalidateQueries')
    let resolveUpload!: (value: { importedCaseCount: number; importedExtractRuleCount: number; importedAssertRuleCount: number }) => void
    const importSpy = vi.spyOn(api, 'importApiCases').mockImplementation(
      () => new Promise((resolve) => { resolveUpload = resolve }),
    )
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    )

    const { result, rerender } = renderHook(
      ({ collectionId }) => useApiCaseImport({ collectionId }),
      { initialProps: { collectionId: 'col-a' }, wrapper },
    )

    act(() => {
      result.current.openCaseImportModal()
      result.current.setCaseImportMode('editor')
      result.current.setImportYamlText('cases:\n  - name: api-from-a')
    })

    act(() => onlineManager.setOnline(false))
    act(() => {
      result.current.handleImportApiCases()
    })
    expect(result.current.isImporting).toBe(true)
    expect(importSpy).not.toHaveBeenCalled()

    // Switch to col-b and open a fresh import form on col-b.
    rerender({ collectionId: 'col-b' })
    expect(result.current.isImporting).toBe(false)
    act(() => {
      result.current.openCaseImportModal()
      result.current.setCaseImportMode('editor')
      result.current.setImportYamlText('cases:\n  - name: api-draft-b')
    })

    act(() => onlineManager.setOnline(true))
    await waitFor(() => expect(importSpy).toHaveBeenCalledTimes(1))
    expect(importSpy).toHaveBeenCalledWith('col-a', expect.any(File), 'collection-col-a.yaml')
    expect(await (importSpy.mock.calls[0][1] as File).text()).toBe('cases:\n  - name: api-from-a')

    act(() => {
      resolveUpload({ importedCaseCount: 2, importedExtractRuleCount: 1, importedAssertRuleCount: 1 })
    })
    await waitFor(() => expect(message.success).toHaveBeenCalled())
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: ['apiCases', 'col-a'] })
    expect(invalidateSpy).not.toHaveBeenCalledWith({ queryKey: ['apiCases', 'col-b'] })
    expect(result.current.caseImportModalOpen).toBe(true)
    expect(result.current.importYamlText).toBe('cases:\n  - name: api-draft-b')
    client.clear()
  })
})
