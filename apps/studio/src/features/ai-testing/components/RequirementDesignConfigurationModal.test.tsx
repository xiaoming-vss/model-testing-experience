import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import { TestThemeProvider } from '@/test/TestThemeProvider'
import { RequirementDesignConfigurationModal, type GenericRequirementDesignKind } from './RequirementDesignConfigurationModal'

const clients: QueryClient[] = []
afterEach(() => {
  cleanup()
  clients.forEach(client => client.clear())
  clients.length = 0
  vi.restoreAllMocks()
})

function response(data: unknown, status = 200) {
  return new Response(
    JSON.stringify({
      code: status === 200 ? 0 : status,
      message: status === 200 ? 'ok' : '保存失败',
      data,
    }),
    { status, headers: { 'Content-Type': 'application/json' } },
  )
}

function mount(kind: GenericRequirementDesignKind, onSaved = vi.fn(), initialTaskId?: string) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  clients.push(client)
  const rendered = render(
    <TestThemeProvider>
      <QueryClientProvider client={client}>
        <RequirementDesignConfigurationModal
          requirementId="req"
          kind={kind}
          initialTaskId={initialTaskId}
          onClose={vi.fn()}
          onSaved={onSaved}
        />
      </QueryClientProvider>
    </TestThemeProvider>,
  )
  return { ...rendered, onSaved }
}

it('UI 生成设置不再接受源码 ZIP，保存后直接完成配置且不携带旧 API interfaceIds', async () => {
  const configurations: Record<string, unknown>[] = []
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const path = new URL(String(input), 'http://localhost').pathname
    if (path.endsWith('/configuration')) {
      configurations.push(JSON.parse(String(init?.body)))
      return response({
        taskId: 'saved-task',
        name: 'UI 测试',
        projectId: 'project',
        instruction: '覆盖失败状态',
      })
    }
    return response({ taskId: 'saved-task', projectId: 'project' })
  })
  const user = userEvent.setup()
  const { onSaved } = mount('ui')
  expect(document.querySelector('input[type="file"]')).toBeNull()
  expect(screen.queryByText(/源码 ZIP/)).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: '保存设置' }))
  await waitFor(() => expect(onSaved).toHaveBeenCalledWith('saved-task'))
  expect(configurations).toHaveLength(1)
  expect(configurations[0]).toMatchObject({ newConfiguration: false })
  expect(configurations[0].requestId).toEqual(expect.any(String))
  expect(configurations[0]).not.toHaveProperty('interfaceIds')
})

it('通用非 API 生成配置在保存失败后展示错误并允许复用同一请求重试', async () => {
  const bodies: Record<string, unknown>[] = []
  vi.spyOn(globalThis, 'fetch')
    .mockImplementationOnce(async (_input, init) => {
      bodies.push(JSON.parse(String(init?.body)))
      return response(null, 400)
    })
    .mockImplementationOnce(async (_input, init) => {
      bodies.push(JSON.parse(String(init?.body)))
      return response({ taskId: 'fn-task' })
    })
  const user = userEvent.setup()
  const { onSaved } = mount('function')
  await user.click(screen.getByRole('button', { name: '保存设置' }))
  expect(await screen.findByText('保存失败')).toBeVisible()
  await user.click(screen.getByRole('button', { name: '保存设置' }))
  await waitFor(() => expect(onSaved).toHaveBeenCalledWith('fn-task'))
  expect(bodies).toHaveLength(2)
  expect(bodies[0].requestId).toBe(bodies[1].requestId)
})
