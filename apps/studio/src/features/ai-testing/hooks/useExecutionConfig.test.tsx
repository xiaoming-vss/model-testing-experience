import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, renderHook, waitFor } from '@testing-library/react'
import { type ReactNode } from 'react'
import { afterEach, expect, it, vi } from 'vitest'
import { api } from '@/services/api'
import { useExecutionConfig, type ExecutionConfigOptions } from './useExecutionConfig'

const model = { connectionId: 'm', status: 'active' }
const a = 'https://git.example/root'
const b = 'https://other.example'
const git = { connectionId: 'g', name: '个人', status: 'active', baseUrl: a }
const llmKey = ['llmConnections', 'p', 'select']
const gitKey = ['gitlabConnections', 'p', 'select']
const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity, retry: false } } })
afterEach(() => {
  cleanup()
  client.clear()
  vi.restoreAllMocks()
})

function setup(options: Partial<ExecutionConfigOptions> = {}, models = [model], connections = [git]) {
  client.setQueryData(llmKey, models)
  client.setQueryData(gitKey, connections)
  return renderHook((props: ExecutionConfigOptions) => useExecutionConfig(props), {
    initialProps: { enabled: true, projectId: 'p', ...options },
    wrapper: ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>,
  })
}

it('queries only when enabled and skips GitLab in none mode', async () => {
  const llm = vi.spyOn(api, 'getLlmConnections').mockRejectedValue(new Error('offline'))
  const gitlab = vi.spyOn(api, 'getGitlabConnections').mockRejectedValue(new Error('offline'))
  const { rerender } = setup({ enabled: false })
  client.clear()
  expect(llm).not.toHaveBeenCalled()
  rerender({ enabled: true, projectId: 'other' })
  await waitFor(() => expect(llm).toHaveBeenCalledWith('other'))
  expect(gitlab).not.toHaveBeenCalled()
  rerender({ enabled: true, projectId: 'other', gitlabMode: 'single' })
  await waitFor(() => expect(gitlab).toHaveBeenCalledWith('other'))
})

it('resolves only active models and single GitLab authorization automatically', () => {
  const { result } = setup({ gitlabMode: 'single' }, [model, { ...model, status: 'disabled' }],
    [git, { ...git, status: 'disabled' }])
  expect(result.current.needsGitlabUi).toBe(false)
  expect(result.current.getResult()).toEqual({ connectionId: 'm', gitlabConnectionId: 'g', instruction: '' })
})

it('keeps a valid manual model and drops invalid selections on refresh', async () => {
  const other = { ...model, connectionId: 'other' }
  const { result } = setup({}, [model, other])
  expect(result.current.blockingReason).toBe('请选择本次使用的模型')
  act(() => result.current.setSelectedModelId('other'))
  client.setQueryData(llmKey, [other, model])
  await waitFor(() => expect(result.current.activeModels[0].connectionId).toBe('other'))
  expect(result.current.getResult().connectionId).toBe('other')
  client.setQueryData(llmKey, [model, { ...model, connectionId: 'new' }])
  await waitFor(() => expect(result.current.ready).toBe(false))
})

it('requires disambiguation and resets the selection and instruction', () => {
  const { result } = setup({ gitlabMode: 'single' }, [model], [git, { ...git, connectionId: 'two' }])
  expect(result.current.blockingReason).toBe('请选择 GitLab 授权')
  act(() => {
    result.current.setGitlabSelection('', 'two')
    result.current.setInstruction('  检查  ')
  })
  expect(result.current.getResult()).toEqual({ connectionId: 'm', instruction: '检查', gitlabConnectionId: 'two' })
  act(() => result.current.reset())
  expect(result.current.ready).toBe(false)
  expect(result.current.instruction).toBe('')
})

it('deduplicates normalized instances and preserves raw binding keys', () => {
  const alias = 'HTTPS://GIT.example:443/root/'
  const { result } = setup({ gitlabMode: 'by-instance', gitlabInstances: [a, alias, b] }, [model],
    [git, { ...git, baseUrl: b, connectionId: 'b1' }, { ...git, baseUrl: b, connectionId: 'b2' }])
  expect(result.current.gitlabInstanceFields).toHaveLength(2)
  expect(result.current.ready).toBe(false)
  act(() => result.current.setGitlabSelection(b, 'b2'))
  expect(result.current.getResult().gitlabConnectionIds).toEqual({ [a]: 'g', [alias]: 'g', [b]: 'b2' })
})

it('blocks incomplete instance information and missing connections', () => {
  const options = { projectId: 'p', enabled: true, gitlabMode: 'by-instance' as const, gitlabInstances: [a] }
  const { result, rerender } = setup(options)
  expect(result.current.getResult().gitlabConnectionIds).toEqual({ [a]: 'g' })
  rerender({ ...options, gitlabInstancesLoading: true })
  expect(result.current.ready).toBe(false)
  rerender({ ...options, gitlabInstancesError: new Error() })
  expect(result.current.ready).toBe(false)
  rerender({ ...options, gitlabInstances: [''] })
  expect(result.current.gitlabConfigError).toBe('关联软件仓库缺少 GitLab 实例信息，请重新选择代码仓库')
  rerender({ ...options, gitlabInstances: [a, b] })
  expect(result.current.gitlabInstanceFields[1].missing).toBe(true)
  expect(() => result.current.getResult()).toThrow('请先配置本人 GitLab 授权')
})
