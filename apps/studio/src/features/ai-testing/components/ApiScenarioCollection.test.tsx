import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, expect, it, vi } from 'vitest'
import { TestThemeProvider } from '@/test/TestThemeProvider'
import { ApiScenarioCollection } from './ApiScenarioCollection'

afterEach(() => { cleanup(); vi.unstubAllGlobals() })

it('lets a user replace a duplicate collection name and replays a transport failure with the same UUID', async () => {
  const title = '查询任务详情'
  const source = { candidateId: 'candidate-2', contentToken: 'adopted-2', scenarioId: 'detail' }
  const attempts: { name: string; requestId: string }[] = []
  const created = new Map<string, string>()
  vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit) => {
    if (url.endsWith('/preview')) return Response.json({ code: 0, data: { ...source, title, inputs: [], items: [] } })
    const body = JSON.parse(String(init.body))
    attempts.push(body)
    if (body.name === title) return Response.json({ code: 2302, message: '该API集合名称已存在', data: {} }, { status: 409 })
    const replayed = created.has(body.requestId)
    if (!replayed) {
      created.set(body.requestId, 'collection')
      throw new TypeError('连接已断开')
    }
    return Response.json({ code: 0, data: { collectionId: created.get(body.requestId), importedCaseCount: 2, replayed } })
  }))
  const client = new QueryClient()
  render(<TestThemeProvider><QueryClientProvider client={client}><MemoryRouter>
    <ApiScenarioCollection requirementId="req" source={source} canImport />
  </MemoryRouter></QueryClientProvider></TestThemeProvider>)

  fireEvent.click(screen.getByRole('button', { name: '生成场景预览' }))
  await screen.findByRole('heading', { name: title })
  fireEvent.click(screen.getByRole('button', { name: '导入为 API 集合' }))
  await screen.findByText(/集合名称已存在/)
  expect(attempts[0]).toMatchObject({ ...source, name: title })
  const name = screen.getByRole('textbox', { name: '集合名称' })
  expect(name).toHaveValue(title)
  expect(screen.getByRole('button', { name: '重试导入' })).toBeDisabled()
  fireEvent.change(name, { target: { value: ' 查询任务详情 · 第二版 ' } })
  fireEvent.click(screen.getByRole('button', { name: '导入为 API 集合' }))
  await screen.findByText('连接已断开')
  fireEvent.click(screen.getByRole('button', { name: '重试导入' }))
  expect(await screen.findByRole('link', { name: '查看 API 集合' })).toHaveAttribute('href', '/api-automation/collections/collection')
  expect(attempts).toHaveLength(3)
  expect(attempts[1]).toMatchObject({ ...source, name: '查询任务详情 · 第二版' })
  expect(attempts[1].requestId).toMatch(/^[a-f0-9-]{36}$/)
  expect(attempts[1].requestId).not.toBe(attempts[0].requestId)
  expect(attempts[2]).toEqual(attempts[1])
  expect(created.size).toBe(1)
})
