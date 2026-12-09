import { useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { act, cleanup, render, renderHook, waitFor } from '@testing-library/react'
import { StrictMode } from 'react'
import { afterEach, expect, it, vi } from 'vitest'
import { useAuthStore } from '@/features/auth/store/auth.store'
import { QueryProvider } from './QueryProvider'
import { usePerfCaseEditor } from '@/features/performance/hooks/usePerfCaseEditor'
import { buildDefaultPerfYaml } from '@/features/performance/utils/perf'
import { getPerfDraftSession } from '@/features/performance/utils/perfDraftStore'
import * as storedFiles from '@/shared/api/files'
import { deferred } from '@/test/deferred'
import { message } from '@/shared/utils/feedback'
import { api } from '@/services/api'
import type { PerfCase, PerfSuite } from '@/features/performance/types'

vi.mock('@/shared/utils/feedback', () => ({
  message: { success: vi.fn(), error: vi.fn(), warning: vi.fn() },
}))

afterEach(() => { cleanup(); vi.restoreAllMocks() })

it('重复挂载不会重复注册权限监听，卸载后停止处理权限与身份变化', () => {
  let client: QueryClient | undefined
  function Probe() { client = useQueryClient(); return null }
  const previousToken = useAuthStore.getState().token
  const view = render(<StrictMode><QueryProvider><Probe /></QueryProvider></StrictMode>)
  const invalidate = vi.spyOn(client!, 'invalidateQueries')
  const clear = vi.spyOn(client!, 'clear')
  act(() => { window.dispatchEvent(new Event('project-permission-denied')) })
  expect(invalidate).toHaveBeenCalledTimes(2)
  act(() => { useAuthStore.setState({ token: 'provider-test-token' }) })
  expect(clear).toHaveBeenCalledTimes(1)
  view.unmount()
  invalidate.mockClear()
  clear.mockClear()
  act(() => {
    window.dispatchEvent(new Event('project-permission-denied'))
    useAuthStore.setState({ token: previousToken })
  })
  expect(invalidate).not.toHaveBeenCalled()
  expect(clear).not.toHaveBeenCalled()
})

it('切换账号和登出都会清除性能草稿，旧账号保存回执不能写入新会话', async () => {
  const previous = useAuthStore.getState()
  const saved: PerfCase = {
    caseId: 'shared-case', suiteId: 'suite', projectId: 'project', name: '共享用例',
    yaml: buildDefaultPerfYaml('共享用例'), orderNo: 1, version: 1, createdBy: 'user-a', dataFiles: [],
  }
  let finishSave!: (value: PerfCase) => void
  const save = vi.spyOn(api, 'updatePerfCase').mockReturnValue(new Promise(resolve => { finishSave = resolve }))
  vi.spyOn(api, 'getPerfSuite').mockResolvedValue(suiteWithCase(saved))
  const { result } = renderHook(() => usePerfCaseEditor(saved.suiteId, saved, true), { wrapper: QueryProvider })
  try {
    act(() => useAuthStore.setState({ token: 'session-a', user: { userId: 'user-a', name: '甲' } }))
    act(() => result.current.applyForm({ ...result.current.current!.form!, name: '甲的草稿' }))
    const sessionA = getPerfDraftSession()
    expect(sessionA.get(saved.caseId)?.form.name).toBe('甲的草稿')
    await act(async () => result.current.saveCase())
    expect(save).toHaveBeenCalledOnce()

    act(() => useAuthStore.setState({ token: 'session-b', user: { userId: 'user-b', name: '乙' } }))
    expect(sessionA.size).toBe(0)
    expect(result.current.current?.form?.name).toBe('共享用例')
    act(() => result.current.applyForm({ ...result.current.current!.form!, name: '乙的草稿' }))
    await act(async () => finishSave({ ...saved, name: '甲的草稿', version: 2 }))
    expect(result.current.current?.form?.name).toBe('乙的草稿')
    expect(getPerfDraftSession().get(saved.caseId)?.form.name).toBe('乙的草稿')

    act(() => useAuthStore.getState().logout())
    expect(getPerfDraftSession().size).toBe(0)
    expect(result.current.current?.form?.name).toBe('共享用例')
  } finally {
    act(() => useAuthStore.getState().setToken(previous.token))
    act(() => useAuthStore.setState({ user: previous.user }))
  }
})

function suiteWithCase(item: PerfCase): PerfSuite {
  return {
    suiteId: item.suiteId, projectId: item.projectId, name: '共享测试集', description: '',
    caseCount: 1, stepCount: 1, dataFileCount: item.dataFiles.length, loadModels: ['vus'],
    cases: [item], lastRunStatus: '', lastRunOutcome: '', createdBy: item.createdBy,
  }
}

it.each(['附件', 'YAML', 'YAML 冲突'])('乙账号在甲的 PATCH 落库前读到旧%s，等待新基线后才写入', async kind => {
  const previous = useAuthStore.getState()
  const saved: PerfCase = {
    caseId: 'shared-patch', suiteId: 'suite', projectId: 'project', name: '共享用例',
    yaml: buildDefaultPerfYaml('共享用例'), orderNo: 1, version: 1, createdBy: 'user-a', dataFiles: [],
  }
  const suiteKey = ['perfSuite', saved.suiteId]
  const writingYaml = kind !== '附件'
  const oldPatch = deferred<void>()
  const freshRead = deferred<PerfSuite>()
  const aFile = { fileId: 'file-a', filename: 'a.csv', size: 1, sha256: '1' }
  const bFile = { fileId: 'file-b', filename: 'b.csv', size: 1, sha256: '2' }
  let persisted = saved
  const success = vi.mocked(message.success).mockClear()
  const read = vi.spyOn(api, 'getPerfSuite').mockImplementation(async () => suiteWithCase(persisted))
  vi.spyOn(storedFiles, 'uploadStoredFile').mockResolvedValueOnce(aFile.fileId).mockResolvedValueOnce(bFile.fileId)
  const save = vi.spyOn(api, 'updatePerfCase').mockImplementation(async (_caseId, payload) => {
    if (useAuthStore.getState().user?.userId === 'user-a') await oldPatch.promise
    persisted = {
      ...persisted, name: payload.name ?? persisted.name, yaml: payload.yaml ?? persisted.yaml,
      dataFiles: payload.dataFileIds ? [aFile, bFile].filter(file => payload.dataFileIds?.includes(file.fileId)) : persisted.dataFiles,
      version: persisted.version + 1,
    }
    return persisted
  })
  const { result } = renderHook(() => {
    const client = useQueryClient()
    const { data } = useQuery({ queryKey: suiteKey, queryFn: () => api.getPerfSuite(saved.suiteId), enabled: false })
    const editor = usePerfCaseEditor(saved.suiteId, data?.cases[0], true)
    return { client, editor, refreshError: editor.baselineRefresh.error }
  }, { wrapper: QueryProvider })
  const write = (name: string) => {
    if (writingYaml) result.current.editor.saveCase()
    else void result.current.editor.attach(new File(['csv'], name))
  }
  const loadSuite = async () => {
    const suite = await api.getPerfSuite(saved.suiteId)
    await act(async () => result.current.client.setQueryData(suiteKey, suite))
    await waitFor(() => expect(result.current.editor.current?.form?.name).toBe(saved.name))
  }
  try {
    act(() => useAuthStore.setState({ token: 'session-a', user: { userId: 'user-a', name: '甲' } }))
    await loadSuite()
    if (writingYaml) {
      const form = result.current.editor.current!.form!
      act(() => result.current.editor.applyForm({ ...form, load: { ...form.load, vus: 3 } }))
    }
    await act(async () => write(aFile.filename))
    expect(save).toHaveBeenCalledTimes(1)

    act(() => useAuthStore.getState().logout())
    act(() => useAuthStore.setState({ token: 'session-b', user: { userId: 'user-b', name: '乙' } }))
    await loadSuite()
    expect(getPerfDraftSession().size).toBe(0)
    expect(result.current.editor.current?.form?.load.vus).toBe(1)
    expect(result.current.editor.write).toBeUndefined()
    if (writingYaml) {
      const form = result.current.editor.current!.form!
      const load = kind === 'YAML 冲突' ? { ...form.load, vus: 4 } : { ...form.load, durationSeconds: 20 }
      act(() => result.current.editor.applyForm({ ...form, load }))
    }
    await act(async () => write(bFile.filename))
    expect(save).toHaveBeenCalledTimes(1)
    expect(result.current.editor.writeBlocked).toBe(true)

    read.mockImplementationOnce(() => {
      expect(useAuthStore.getState().user?.userId).toBe('user-b')
      return freshRead.promise
    })
    await act(async () => oldPatch.resolve())
    expect(result.current.client.getQueryData<PerfSuite>(suiteKey)?.cases[0].version).toBe(1)
    expect(success).not.toHaveBeenCalled()
    await act(async () => write(bFile.filename))
    expect(save).toHaveBeenCalledTimes(1)
    expect(result.current.editor.writeBlocked).toBe(true)
    await waitFor(() => expect(read).toHaveBeenLastCalledWith(saved.suiteId, {
      cache: 'no-store', signal: expect.any(AbortSignal),
    }))

    if (kind === 'YAML') {
      await act(async () => freshRead.reject(new Error('读取暂时不可用')))
      await waitFor(() => expect(result.current.refreshError?.message).toBe('读取暂时不可用'))
      expect(result.current.editor.writeBlocked).toBe(true)
      expect(result.current.editor.current?.form?.load.durationSeconds).toBe(20)
      await act(async () => write(bFile.filename))
      expect(save).toHaveBeenCalledTimes(1)
      await act(async () => { await result.current.editor.baselineRefresh.refetch() })
    } else {
      await act(async () => freshRead.resolve(suiteWithCase(persisted)))
    }
    if (kind === 'YAML 冲突') {
      await waitFor(() => expect(result.current.editor.current?.draftConflict).toBe(true))
      expect(getPerfDraftSession().get(saved.caseId)?.form.load.vus).toBe(4)
      expect(result.current.editor.current?.form?.load.vus).toBe(4)
      await act(async () => write(bFile.filename))
      expect(save).toHaveBeenCalledTimes(1)
      act(() => result.current.editor.resetCase())
      const form = result.current.editor.current!.form!
      expect(form.load.vus).toBe(3)
      act(() => result.current.editor.applyForm({ ...form, load: { ...form.load, durationSeconds: 20 } }))
    }
    await waitFor(() => expect(result.current.editor.writeBlocked).toBe(false))
    if (writingYaml) {
      expect(result.current.editor.current?.form?.load).toMatchObject({ vus: 3, durationSeconds: 20 })
      expect(getPerfDraftSession().get(saved.caseId)?.form.load.durationSeconds).toBe(20)
    }
    await act(async () => write(bFile.filename))
    expect(save).toHaveBeenCalledTimes(2)
    expect(persisted.version).toBe(3)
    if (writingYaml) {
      expect(persisted.yaml).toContain('vus: 3')
      expect(persisted.yaml).toContain('duration: 20s')
    } else {
      expect(persisted.dataFiles.map(file => file.fileId)).toEqual(['file-a', 'file-b'])
    }
  } finally {
    await act(async () => { oldPatch.resolve(); freshRead.resolve(suiteWithCase(persisted)) })
    act(() => useAuthStore.getState().setToken(previous.token))
    act(() => useAuthStore.setState({ user: previous.user }))
  }
})
