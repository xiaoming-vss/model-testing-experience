import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, useLocation } from 'react-router-dom'
import { afterEach, expect, it, vi } from 'vitest'
import { api } from '@/services/api'
import { listResponse } from '@/test/listResponse'
import { useExecutionConfig, type ExecutionConfigOptions } from '../hooks/useExecutionConfig'
import { ExecutionConfigSection } from './ExecutionConfigSection'

const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity, retry: false } } })
const model = { connectionId: 'm', name: '模型甲', status: 'active' }
const a = 'https://a.example'
const b = 'https://b.example'
const git = { connectionId: 'g', name: '授权甲', baseUrl: a, status: 'active' }
const other = { ...git, connectionId: 'other', name: '授权乙' }
const close = vi.fn()
afterEach(() => {
  cleanup()
  client.clear()
  vi.restoreAllMocks()
  close.mockClear()
})

function Harness(options: Partial<ExecutionConfigOptions>) {
  const config = useExecutionConfig({ projectId: 'p', enabled: true, ...options })
  const location = useLocation()
  return <>
    <ExecutionConfigSection config={config} onNavigateAway={close} />
    <button disabled={!config.ready}>提交</button>
    <output>{location.pathname + location.search}</output>
  </>
}

function setup(options: Partial<ExecutionConfigOptions> = {}, connections = [git], models: typeof model[] | null = [model]) {
  if (models) client.setQueryData(['llmConnections', 'p', 'select'], models)
  client.setQueryData(['gitlabConnections', 'p', 'select'], connections)
  render(<QueryClientProvider client={client}><MemoryRouter><Harness {...options} /></MemoryRouter></QueryClientProvider>)
  return userEvent.setup()
}

it('shows the model name alone and hides a unique GitLab connection', () => {
  setup({ gitlabMode: 'single' })
  expect(screen.getByText('模型甲')).toBeInTheDocument()
  expect(screen.queryByText(/undefined|GitLab/)).toBeNull()
  expect(screen.getAllByRole('combobox')).toHaveLength(1)
  expect(screen.getByText('提交')).toBeEnabled()
})

it('closes before navigating to LLM settings', async () => {
  const user = setup({}, [], [])
  expect(screen.getByText('提交')).toBeDisabled()
  await user.click(screen.getByText('去基础服务配置'))
  expect(close).toHaveBeenCalledOnce()
  expect(screen.getByText('/base-services?tab=llm')).toBeInTheDocument()
})

it('retries a failed model query', async () => {
  const request = vi.spyOn(api, 'getLlmConnections').mockRejectedValueOnce(new Error('offline'))
    .mockResolvedValueOnce(listResponse([]))
  const user = setup({}, [], null)
  await user.click(await screen.findByRole('button', { name: /重\s*试/ }))
  expect(await screen.findByText('去基础服务配置')).toBeInTheDocument()
  expect(request).toHaveBeenCalledTimes(2)
})

it.each(['single', 'by-instance'] as const)('guides missing %s connections to GitLab settings', async gitlabMode => {
  const user = setup({ gitlabMode, gitlabInstances: [a, b] }, gitlabMode === 'single' ? [] : [git])
  expect(screen.getByText('提交')).toBeDisabled()
  if (gitlabMode === 'by-instance') expect(screen.getByText(/b\.example/)).toBeInTheDocument()
  await user.click(screen.getByText('去基础服务配置'))
  expect(close).toHaveBeenCalledOnce()
  expect(screen.getByText('/base-services?tab=gitlab')).toBeInTheDocument()
})

it.each(['single', 'by-instance'] as const)('shows only ambiguous %s choices', async gitlabMode => {
  const connections = [git, other]
  if (gitlabMode === 'by-instance') connections.push({ ...git, connectionId: 'b', baseUrl: b })
  const user = setup({ gitlabMode, gitlabInstances: [a, b] }, connections)
  expect(screen.getByText('提交')).toBeDisabled()
  expect(screen.queryByText(/b\.example/)).toBeNull()
  const label = gitlabMode === 'single' ? 'GitLab 授权' : 'GitLab 授权 · ' + a
  await user.click(screen.getByRole('combobox', { name: label }))
  await user.click(await screen.findByText('授权乙 · ' + a))
  expect(screen.getByText('提交')).toBeEnabled()
})
