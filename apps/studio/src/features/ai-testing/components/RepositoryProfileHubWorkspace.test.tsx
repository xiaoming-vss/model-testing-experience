import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, expect, it, vi } from 'vitest'
import { TestThemeProvider } from '@/test/TestThemeProvider'
import type { RequirementRepositoryProfileWorkspace } from '../hooks/useRequirementRepositoryProfileWorkspace'
import { RepositoryProfileHubWorkspace } from './RepositoryProfileHubWorkspace'
import { useStageRunPrompt } from './StageRunModal'

vi.mock('@/domain/projects/hooks/useProjectAccess', () => ({ useProjectAccess: () => ({ can: () => true }) }))
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

it('仓库画像关闭时取消接口匹配确认，不提交匹配请求', async () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const fetcher = vi.fn(async (url: string, init?: RequestInit) => {
    const data = url.endsWith('/current') ? {
      stage: 'interface_config', currentToken: 'slot', candidateId: null, active: false,
      capabilities: { unifiedEnabled: true, matchEnabled: true },
    } : url.endsWith('/attempts/latest') ? { attempt: null }
      : url.endsWith('/llm/connections') ? { items: [{ connectionId: 'llm', name: '本人模型', status: 'active' }], total: 1 }
        : { items: [], total: 0, page: 1, pageSize: 20 }
    return Response.json({ code: 0, data }, { status: init?.method === 'POST' ? 400 : 200 })
  })
  vi.stubGlobal('fetch', fetcher)
  function Host({ open }: { open: boolean }) {
    const runPrompt = useStageRunPrompt('project')
    return <>{runPrompt.dialog}
      <RepositoryProfileHubWorkspace open={open} activeTab="match" projectId="project" requirementId="req"
        profileWorkspace={{} as RequirementRepositoryProfileWorkspace} chooseConnection={runPrompt.prompt}
        onTabChange={vi.fn()} onClose={vi.fn()} onOpenExtraction={vi.fn()} />
    </>
  }
  const view = (open: boolean) => <TestThemeProvider><QueryClientProvider client={client}>
    <MemoryRouter><Host open={open} /></MemoryRouter>
  </QueryClientProvider></TestThemeProvider>
  const result = render(view(true))
  const empty = await screen.findByLabelText('空接口配置')
  fireEvent.click(within(empty).getByRole('button', { name: '重新匹配' }))
  await screen.findByText('重新匹配接口')
  await screen.findByText('本人模型')
  result.rerender(view(false))
  await waitFor(() => expect(screen.queryByText('重新匹配接口')).toBeNull())
  expect(fetcher.mock.calls.some(([, init]) => init?.method === 'POST')).toBe(false)
  result.unmount()
  client.clear()
})
