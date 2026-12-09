import { useQueryClient, type QueryClient } from '@tanstack/react-query'
import { act, cleanup, render, renderHook } from '@testing-library/react'
import { StrictMode } from 'react'
import { afterEach, expect, it, vi } from 'vitest'
import { useAuthStore } from '@/features/auth/store/auth.store'
import { QueryProvider } from './QueryProvider'
import { usePerfCaseEditor } from '@/features/performance/hooks/usePerfCaseEditor'
import { buildDefaultPerfYaml } from '@/features/performance/utils/perf'
import { getPerfDraftSession } from '@/features/performance/utils/perfDraftStore'
import { deferred } from '@/test/deferred'
import { message } from '@/shared/utils/feedback'
import { api } from '@/services/api'
import type { PerfCase } from '@/features/performance/types'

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

it('换账号后同一性能用例等待旧账号已发出的 PATCH 结算再写入', async () => {
  const previous = useAuthStore.getState()
  const saved: PerfCase = {
    caseId: 'shared-patch', suiteId: 'suite', projectId: 'project', name: '共享用例',
    yaml: buildDefaultPerfYaml('共享用例'), orderNo: 1, version: 1, createdBy: 'user-a', dataFiles: [],
  }
  const oldPatch = deferred<void>()
  let persisted = saved
  const success = vi.mocked(message.success).mockClear()
  const save = vi.spyOn(api, 'updatePerfCase').mockImplementation(async (_caseId, payload) => {
    if (payload.name === '甲的草稿') await oldPatch.promise
    persisted = { ...persisted, name: payload.name!, yaml: payload.yaml!, version: persisted.version + 1 }
    return persisted
  })
  const { result } = renderHook(() => ({
    client: useQueryClient(),
    editor: usePerfCaseEditor(saved.suiteId, saved, true),
  }), { wrapper: QueryProvider })
  try {
    act(() => useAuthStore.setState({ token: 'session-a', user: { userId: 'user-a', name: '甲' } }))
    act(() => result.current.editor.applyForm({ ...result.current.editor.current!.form!, name: '甲的草稿' }))
    await act(async () => result.current.editor.saveCase())
    expect(save).toHaveBeenCalledWith(saved.caseId, expect.objectContaining({ name: '甲的草稿' }))

    act(() => useAuthStore.getState().logout())
    act(() => useAuthStore.setState({ token: 'session-b', user: { userId: 'user-b', name: '乙' } }))
    expect(getPerfDraftSession().size).toBe(0)
    expect(result.current.editor.current?.form?.name).toBe('共享用例')
    const suiteKey = ['perfSuite', saved.suiteId]
    const loadedSuite = { cases: [saved] }
    act(() => result.current.client.setQueryData(suiteKey, loadedSuite))
    act(() => result.current.editor.applyForm({ ...result.current.editor.current!.form!, name: '乙的草稿' }))
    await act(async () => result.current.editor.saveCase())
    expect(save).toHaveBeenCalledTimes(1)
    expect(result.current.editor.write).toBeUndefined()
    expect(result.current.editor.uploadProps.disabled).toBe(true)

    await act(async () => oldPatch.resolve())
    expect(result.current.client.getQueryData(suiteKey)).toEqual(loadedSuite)
    expect(result.current.editor.current?.form?.name).toBe('乙的草稿')
    expect(getPerfDraftSession().get(saved.caseId)?.form.name).toBe('乙的草稿')
    expect(success).not.toHaveBeenCalled()
    expect(result.current.editor.uploadProps.disabled).toBe(false)
    await act(async () => result.current.editor.saveCase())
    expect(save).toHaveBeenCalledTimes(2)
    expect(persisted).toMatchObject({ name: '乙的草稿', version: 3 })
    expect(persisted.yaml).toContain('乙的草稿')
    expect(result.current.client.getQueryData<typeof loadedSuite>(suiteKey)?.cases[0].name).toBe('乙的草稿')
  } finally {
    await act(async () => oldPatch.resolve())
    act(() => useAuthStore.getState().setToken(previous.token))
    act(() => useAuthStore.setState({ user: previous.user }))
  }
})
