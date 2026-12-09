import { QueryClient, QueryClientProvider, onlineManager } from '@tanstack/react-query'
import { act, renderHook, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { message } from '@/shared/utils/feedback'
import { buildYamlImportPayload, useYamlCaseImport, type YamlImportRequest } from './useYamlCaseImport'

vi.mock('@/shared/utils/feedback', () => ({
  message: { success: vi.fn(), warning: vi.fn(), error: vi.fn() },
}))

function createWrapper() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return {
    client,
    wrapper: ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    ),
  }
}

afterEach(() => {
  onlineManager.setOnline(true)
  vi.clearAllMocks()
})

describe('buildYamlImportPayload', () => {
  it('validates upload file presence and extension', () => {
    expect(buildYamlImportPayload({
      mode: 'upload',
      file: null,
      yamlText: '',
      generatedFileName: 'collection-1.yaml',
    })).toEqual({ ok: false, warning: '请上传 YAML 文件' })

    const invalidFile = new File(['hello'], 'cases.txt', { type: 'text/plain' })
    expect(buildYamlImportPayload({
      mode: 'upload',
      file: invalidFile,
      yamlText: '',
      generatedFileName: 'collection-1.yaml',
    })).toEqual({ ok: false, warning: '仅支持 .yaml 或 .yml 文件' })

    const yamlFile = new File(['cases: []'], 'smoke.yml', { type: 'application/x-yaml' })
    expect(buildYamlImportPayload({
      mode: 'upload',
      file: yamlFile,
      yamlText: '',
      generatedFileName: 'collection-1.yaml',
    })).toEqual({ ok: true, payload: { file: yamlFile, filename: 'smoke.yml' } })
  })

  it('validates editor content and wraps trimmed YAML into a File', async () => {
    expect(buildYamlImportPayload({
      mode: 'editor',
      file: null,
      yamlText: '   ',
      generatedFileName: 'ui-suite-9.yaml',
    })).toEqual({ ok: false, warning: '请输入 YAML 内容' })

    const built = buildYamlImportPayload({
      mode: 'editor',
      file: null,
      yamlText: '  name: demo\n  steps: []  ',
      generatedFileName: 'ui-suite-9.yaml',
    })
    expect(built.ok).toBe(true)
    if (!built.ok) return
    expect(built.payload.filename).toBe('ui-suite-9.yaml')
    expect(built.payload.file).toBeInstanceOf(File)
    expect((built.payload.file as File).name).toBe('ui-suite-9.yaml')
    expect(built.payload.file.type).toBe('application/x-yaml')
    expect(await built.payload.file.text()).toBe('name: demo\n  steps: []')
  })
})

describe('useYamlCaseImport', () => {
  it('submits editor YAML, resets modal state on success, and invokes caller callback', async () => {
    const onUpload = vi.fn().mockResolvedValue({ importedCaseCount: 2 })
    const onSuccess = vi.fn()
    const { wrapper, client } = createWrapper()

    const { result } = renderHook(
      ({ targetId }) =>
        useYamlCaseImport({
          targetId,
          generatedFileName: `collection-${targetId}.yaml`,
          onUpload,
          onSuccess,
        }),
      { initialProps: { targetId: 'col-1' }, wrapper },
    )

    act(() => {
      result.current.openCaseImportModal()
      result.current.setCaseImportMode('editor')
      result.current.setImportYamlText('cases:\n  - name: demo')
    })
    expect(result.current.caseImportModalOpen).toBe(true)

    act(() => {
      result.current.submitCaseImport()
    })

    await waitFor(() => expect(onSuccess).toHaveBeenCalledWith({ importedCaseCount: 2 }, { targetId: 'col-1' }))
    expect(onUpload).toHaveBeenCalledWith(expect.objectContaining({ targetId: 'col-1', filename: 'collection-col-1.yaml' }))
    expect(result.current.caseImportModalOpen).toBe(false)
    expect(result.current.caseImportMode).toBe('upload')
    expect(result.current.importYamlFile).toBeNull()
    expect(result.current.importYamlText).toBe('')
    client.clear()
  })

  it('blocks closing while pending, resets on idle close, and keeps input on failure', async () => {
    let rejectUpload!: (error: Error) => void
    const onUpload = vi.fn(() => new Promise((_resolve, reject) => { rejectUpload = reject }))
    const onSuccess = vi.fn()
    const { wrapper, client } = createWrapper()

    const { result, rerender } = renderHook(
      ({ targetId }) =>
        useYamlCaseImport({
          targetId,
          generatedFileName: `ui-suite-${targetId}.yaml`,
          onUpload,
          onSuccess,
        }),
      { initialProps: { targetId: 'suite-1' }, wrapper },
    )

    act(() => {
      result.current.openCaseImportModal()
      result.current.setCaseImportMode('editor')
      result.current.setImportYamlText('steps: []')
    })
    act(() => {
      result.current.submitCaseImport()
    })
    await waitFor(() => expect(result.current.isImporting).toBe(true))

    // Cannot close while upload is in flight.
    act(() => {
      result.current.closeCaseImportModal()
    })
    expect(result.current.caseImportModalOpen).toBe(true)

    // Failure keeps modal and user input open for correction.
    act(() => {
      rejectUpload(new Error('YAML 格式无效'))
    })
    await waitFor(() => expect(message.error).toHaveBeenCalledWith('YAML 格式无效'))
    expect(result.current.caseImportModalOpen).toBe(true)
    expect(result.current.importYamlText).toBe('steps: []')
    expect(onSuccess).not.toHaveBeenCalled()

    // Switching target resets modal state cleanly.
    rerender({ targetId: 'suite-2' })
    expect(result.current.caseImportModalOpen).toBe(false)
    expect(result.current.caseImportMode).toBe('upload')
    expect(result.current.importYamlText).toBe('')

    // Idle close resets all input state.
    act(() => {
      result.current.openCaseImportModal()
      result.current.setCaseImportMode('editor')
      result.current.setImportYamlText('draft')
    })
    act(() => {
      result.current.closeCaseImportModal()
    })
    expect(result.current.caseImportModalOpen).toBe(false)
    expect(result.current.caseImportMode).toBe('upload')
    expect(result.current.importYamlText).toBe('')
    client.clear()
  })

  it('warns without calling upload when validation fails or targetId is empty', () => {
    const onUpload = vi.fn()
    const { wrapper, client } = createWrapper()

    const { result, rerender } = renderHook(
      ({ targetId }) =>
        useYamlCaseImport({
          targetId,
          generatedFileName: 'cases.yaml',
          onUpload,
          onSuccess: vi.fn(),
        }),
      { initialProps: { targetId: '' }, wrapper },
    )

    act(() => {
      result.current.submitCaseImport()
    })
    expect(onUpload).not.toHaveBeenCalled()
    expect(message.warning).not.toHaveBeenCalled()

    rerender({ targetId: 'col-1' })
    act(() => {
      result.current.submitCaseImport()
    })
    expect(onUpload).not.toHaveBeenCalled()
    expect(message.warning).toHaveBeenCalledWith('请上传 YAML 文件')
    client.clear()
  })

  it('freezes target and payload while offline and keeps target B form intact when A settles late', async () => {
    let resolveUploadA!: (value: { importedCaseCount: number }) => void
    const onUpload = vi.fn<(request: YamlImportRequest) => Promise<{ importedCaseCount: number }>>(
      () => new Promise<{ importedCaseCount: number }>((resolve) => { resolveUploadA = resolve }),
    )
    const onSuccess = vi.fn()
    const { wrapper, client } = createWrapper()

    const { result, rerender } = renderHook(
      ({ targetId }) =>
        useYamlCaseImport({
          targetId,
          generatedFileName: `collection-${targetId}.yaml`,
          onUpload,
          onSuccess,
        }),
      { initialProps: { targetId: 'col-a' }, wrapper },
    )

    act(() => {
      result.current.openCaseImportModal()
      result.current.setCaseImportMode('editor')
      result.current.setImportYamlText('cases:\n  - name: from-a')
    })

    // Queue while offline: isImporting turns true immediately for col-a, upload waits for network.
    act(() => onlineManager.setOnline(false))
    act(() => {
      result.current.submitCaseImport()
    })
    expect(result.current.isImporting).toBe(true)
    expect(onUpload).not.toHaveBeenCalled()

    // Switch to col-b and open a fresh import form on col-b.
    rerender({ targetId: 'col-b' })
    expect(result.current.isImporting).toBe(false)
    act(() => {
      result.current.openCaseImportModal()
      result.current.setCaseImportMode('editor')
      result.current.setImportYamlText('cases:\n  - name: draft-for-b')
    })

    // Reconnect: paused upload must still go to col-a with col-a's frozen file.
    act(() => onlineManager.setOnline(true))
    await waitFor(() => expect(onUpload).toHaveBeenCalledTimes(1))
    expect(onUpload).toHaveBeenCalledWith(expect.objectContaining({
      targetId: 'col-a',
      filename: 'collection-col-a.yaml',
    }))
    const uploadedFile = onUpload.mock.calls[0]?.[0].file
    expect(uploadedFile).toBeDefined()
    expect(await uploadedFile!.text()).toBe('cases:\n  - name: from-a')

    // Late receipt from col-a invokes onSuccess for col-a and does NOT clear col-b's open form.
    act(() => {
      resolveUploadA({ importedCaseCount: 3 })
    })
    await waitFor(() => expect(onSuccess).toHaveBeenCalledWith({ importedCaseCount: 3 }, { targetId: 'col-a' }))
    expect(result.current.caseImportModalOpen).toBe(true)
    expect(result.current.caseImportMode).toBe('editor')
    expect(result.current.importYamlText).toBe('cases:\n  - name: draft-for-b')
    client.clear()
  })
})
