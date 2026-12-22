import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createRef, useImperativeHandle, type ReactNode } from 'react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { seedOwnerProject } from '@/test/projectAccess'
import { TestThemeProvider } from '@/test/TestThemeProvider'
import type { ExecutionConfigResult } from '../hooks/useExecutionConfig'
import { StageRunModal, useStageRunPrompt } from './StageRunModal'

const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity, retry: false } } })
beforeEach(() => {
  seedOwnerProject(client)
  client.setQueryData(['llmConnections', 'project-1', 'select'], [
    { connectionId: 'm', status: 'active', name: '模型甲', modelId: 'v1' },
  ])
})
afterEach(() => {
  cleanup()
  client.clear()
})

function Wrapper({ children }: { children: ReactNode }) {
  return <QueryClientProvider client={client}><MemoryRouter>
    <TestThemeProvider>{children}</TestThemeProvider>
  </MemoryRouter></QueryClientProvider>
}

const props = { open: true, projectId: 'project-1', title: '生成测试点', onCancel: vi.fn(), onConfirm: vi.fn() }

it('renders a centered 520px dialog with an optional source section and disabled reason', () => {
  render(<StageRunModal {...props} showInstruction={false} confirmDisabled confirmDisabledReason="请选择来源">
    已选材料
  </StageRunModal>, { wrapper: Wrapper })
  expect(screen.getByRole('dialog')).toHaveStyle({ width: '520px' })
  expect(screen.getByText('已选材料')).toBeInTheDocument()
  expect(screen.getByText('执行配置').closest('section')).toHaveClass('border-t')
  expect(screen.queryByRole('textbox')).toBeNull()
  expect(screen.getByText('请选择来源')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: '开始生成' })).toBeDisabled()
})

it('omits the divider without children and resets the instruction across sessions', async () => {
  const user = userEvent.setup()
  const { rerender } = render(<StageRunModal {...props} />, { wrapper: Wrapper })
  expect(screen.getByText('执行配置').closest('section')).not.toHaveClass('border-t')
  await user.type(screen.getByLabelText('生成要求（选填）'), '前次输入')
  rerender(<StageRunModal {...props} open={false} />)
  rerender(<StageRunModal {...props} />)
  expect(screen.getByRole('textbox')).toHaveValue('')
  expect(screen.getByText('模型甲 · v1')).toBeInTheDocument()
})

function setup() {
  const prompt = createRef<ReturnType<typeof useStageRunPrompt>['prompt']>()
  function Harness() {
    const run = useStageRunPrompt('project-1')
    useImperativeHandle(prompt, () => run.prompt)
    return run.dialog
  }
  const view = render(<Harness />, { wrapper: Wrapper })
  const controller = new AbortController()
  let result!: Promise<ExecutionConfigResult>
  act(() => { result = prompt.current!({ title: '运行', summary: '运行摘要', signal: controller.signal }) })
  return { result, controller, user: userEvent.setup(), unmount: view.unmount }
}

it('requires confirmation even with one model and resolves with the input', async () => {
  const { result, user } = setup()
  expect(screen.getByText('运行摘要')).toBeInTheDocument()
  await user.type(screen.getByRole('textbox'), '检查边界')
  await user.click(screen.getByRole('button', { name: '开始生成' }))
  await expect(result).resolves.toEqual({ connectionId: 'm', instruction: '检查边界' })
  expect(screen.queryByRole('dialog')).toBeNull()
})

it('rejects on cancel', async () => {
  const { result, user } = setup()
  const rejected = expect(result).rejects.toThrow('已取消操作')
  await user.click(screen.getByRole('button', { name: /取\s*消/ }))
  await rejected
  expect(screen.queryByRole('dialog')).toBeNull()
})

it.each(['abort', 'unmount'])('rejects on %s', async event => {
  const { result, controller, unmount } = setup()
  const rejected = expect(result).rejects.toThrow('页面已关闭')
  if (event === 'abort') act(() => controller.abort())
  else unmount()
  await rejected
  expect(screen.queryByRole('dialog')).toBeNull()
})
