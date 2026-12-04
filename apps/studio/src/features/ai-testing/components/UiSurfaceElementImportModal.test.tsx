import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { MemoryRouter } from 'react-router-dom'
import { generationChainApi } from '../api/generationChain.api'
import type { UiSurfaceElementImportResult } from '../api/generationChain.api'
import { UiSurfaceElementImportModal } from './UiSurfaceElementImportModal'

vi.mock('../api/generationChain.api', () => ({
  generationChainApi: { uiSurfaceElementImport: vi.fn() },
}))

const preview: UiSurfaceElementImportResult = {
  dryRun: true,
  repository: { softwareRepositoryId: 'repo-1', name: '前台应用' },
  groups: [
    {
      routeTemplate: '/records', name: '记录', status: 'create', total: 4,
      create: 2, existing: 1, skipped: 1, verified: 1, pending: 1,
    },
    {
      routeTemplate: '/orders/:id', name: '订单详情', status: 'create', total: 3,
      create: 2, existing: 0, skipped: 1, verified: 1, pending: 1,
    },
  ],
  totals: { total: 7, create: 4, existing: 1, skipped: 2, verified: 2, pending: 2 },
  skippedItems: [
    { controlId: 'c1', name: '状态列', pageId: 'records', routeTemplate: '/records', reason: 'ambiguous' },
    { controlId: 'c2', name: '行编辑', pageId: 'orders', routeTemplate: '/orders/:id', reason: 'parameterized' },
  ],
  createdElementIds: [],
}

const result: UiSurfaceElementImportResult = {
  ...preview,
  dryRun: false,
  groups: [preview.groups[0]],
  totals: { total: 3, create: 2, existing: 1, skipped: 1, verified: 1, pending: 1 },
  createdElementIds: ['e1', 'e2'],
}

function renderModal() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const onClose = vi.fn()
  render(<MemoryRouter><QueryClientProvider client={client}>
    <UiSurfaceElementImportModal open requirementId="req-1" currentToken="token-1" candidateId="candidate-1" onClose={onClose} />
  </QueryClientProvider></MemoryRouter>)
  return { client, onClose }
}

beforeEach(() => {
  vi.mocked(generationChainApi.uiSurfaceElementImport).mockReset()
})
afterEach(() => {
  cleanup()
  document.querySelectorAll('.ant-modal-root').forEach(element => element.remove())
})

it('previews per-page counts, filters pages and imports the selection', async () => {
  vi.mocked(generationChainApi.uiSurfaceElementImport).mockImplementation(async (_requirementId, body) =>
    body.dryRun ? preview : result)
  renderModal()

  expect(await screen.findByText('本次可导入')).toBeInTheDocument()
  const summary = screen.getByText('本次可导入').closest('div')!.parentElement!
  expect(within(summary).getAllByText('4')[0]).toBeInTheDocument()
  expect(screen.getAllByText('/records')[0]).toBeInTheDocument()
  expect(screen.getAllByText('/orders/:id')[0]).toBeInTheDocument()
  expect(await screen.findByRole('button', { name: /导入 4 个元素/ })).toBeInTheDocument()

  fireEvent.click(screen.getByLabelText('导入 订单详情'))
  expect(await screen.findByRole('button', { name: /导入 2 个元素/ })).toBeInTheDocument()

  fireEvent.click(await screen.findByRole('button', { name: /导入 2 个元素/ }))

  expect(await screen.findByText('已导入 2 个元素到「前台应用」')).toBeInTheDocument()
  expect(generationChainApi.uiSurfaceElementImport).toHaveBeenLastCalledWith('req-1', {
    expectedCurrentToken: 'token-1',
    dryRun: false,
    routeTemplates: ['/records'],
  })
  expect(screen.getByRole('link', { name: /查看元素库/ })).toHaveAttribute(
    'href', '/asset-library?tab=elements&softwareRepositoryId=repo-1',
  )
})

it('shows skip reasons and blocks import when nothing is written', async () => {
  const empty = {
    ...preview,
    groups: [],
    totals: { total: 1, create: 0, existing: 0, skipped: 1, verified: 0, pending: 0 },
    skippedItems: [preview.skippedItems[0]],
  }
  vi.mocked(generationChainApi.uiSurfaceElementImport).mockResolvedValue(empty)
  renderModal()

  expect(await screen.findByText('当前盘点没有可导入的元素')).toBeInTheDocument()
  expect(screen.getByText('跳过 1 个元素')).toBeInTheDocument()
  await waitFor(() => expect(screen.getByRole('button', { name: /导入元素/ })).toBeDisabled())
})

it('offers a retry when the preview fails', async () => {
  vi.mocked(generationChainApi.uiSurfaceElementImport)
    .mockRejectedValueOnce(new Error('当前采用内容已变化'))
    .mockResolvedValueOnce(preview)
  renderModal()

  expect(await screen.findByText('当前采用内容已变化')).toBeInTheDocument()
  fireEvent.click(await screen.findByRole('button', { name: /重新预演/ }))
  await waitFor(() => expect(screen.getByText('本次可导入')).toBeInTheDocument())
})
