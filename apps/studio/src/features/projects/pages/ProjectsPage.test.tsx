import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, expect, it, vi } from 'vitest'
import { useWorkbenchStore } from '@/domain/projects/store/workbench.store'
import { api } from '@/services/api'
import { ProjectsPage } from './ProjectsPage'

const clients: QueryClient[] = []
afterEach(() => { cleanup(); clients.splice(0).forEach(client => client.clear()); vi.restoreAllMocks() })

function mount(initialSearch = '', documentType = 'word', empty = false) {
  useWorkbenchStore.setState({ activeProjectId: 'p1', projectModalOpen: false, editingProject: null })
  const paths: string[] = []
  const project = { projectId: 'p1', name: '项目', role: 'owner', permissions: ['read', 'write', 'execute', 'manage'] }
  const sprints = [
    { sprintId: 's1', projectId: 'p1', name: '迭代1', status: 'running', startTime: '2026-12-10T00:00:00Z', endTime: '2026-12-20T00:00:00Z', requirementCount: 21, passRate: 94.5 },
    { sprintId: 's2', projectId: 'p1', name: '迭代2', status: 'planned', startTime: '2026-12-21T00:00:00Z', endTime: '2026-12-30T00:00:00Z', requirementCount: 3, passRate: null },
    { sprintId: 's3', projectId: 'p1', name: '迭代3', status: 'completed', startTime: '2026-11-01T00:00:00Z', endTime: '2026-11-30T00:00:00Z', requirementCount: 5, passRate: 98.0 },
  ]
  const snapshot = {
    snapshotDate: '2026-12-16',
    function: { total: 20, executed: 16, pending: 4, success: 15, failed: 1 },
    api: { total: 0, executed: 0, pending: 0, success: 0, failed: 0 },
    ui: { total: 0, executed: 0, pending: 0, success: 0, failed: 0 },
    bug: { total: 2, resolved: 1, closed: 0, unresolved: 1, fatal: 0, serious: 1, normal: 1, suggestion: 0 },
  }
  vi.spyOn(globalThis, 'fetch').mockImplementation(async input => {
    const path = String(input)
    paths.push(path)
    const url = new URL(path, 'http://localhost')
    const page = Number(url.searchParams.get('page') ?? 1)
    const sprintId = url.searchParams.get('sprintId') ?? url.pathname.match(/\/sprints\/(s\d)\//)?.[1] ?? 's1'
    const requirements = Array.from({ length: page === 1 ? 8 : 1 }, (_, n) => ({
      requirementId: `${sprintId}-r${page}-${n}`,
      sprintId,
      sprintName: `迭代${sprintId.slice(1)}`,
      name: `需求${page}-${n}`,
      createdAt: '2026-10-13T05:21:04Z',
      codeBindings: n === 0 ? [{ repository: 'team/service', branch: 'dev' }, { repository: 'team/web', branch: 'main' }] : [],
      documentType,
      documentFileId: n === 0 ? 'file-1' : undefined,
      documentFilename: n === 0 ? '需求说明.docx' : undefined,
    }))
    const data = path === '/v1/projects' ? { items: [project], total: 1 }
      : path === '/v1/projects/p1' ? project
        : path.endsWith('/sprints') ? { items: empty ? [] : sprints, total: empty ? 0 : sprints.length }
          : path.includes('/daily-metrics/') ? snapshot
            : path.includes('/daily-metrics?') ? { items: [snapshot], total: 1 }
              : url.pathname.endsWith('/requirements') ? { items: requirements, total: 21 }
                : { items: [], total: 0 }
    return new Response(JSON.stringify({ code: 0, message: 'ok', data }))
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  clients.push(client)
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[`/projects${initialSearch}`]}>
        <ProjectsPage />
      </MemoryRouter>
    </QueryClientProvider>,
  )
  return { paths, client }
}

it('进入迭代与需求双栏工作台，默认选中进行中迭代且不提前拉取质量看板或绑定', async () => {
  const { paths, client } = mount()
  await waitFor(() => expect(document.querySelectorAll('.requirements-card').length).toBe(8))
  await waitFor(() => expect(client.isFetching()).toBe(0))

  const sidebar = screen.getByRole('complementary', { name: '迭代时间线' })
  expect(within(sidebar).getByText('迭代1')).toBeInTheDocument()
  expect(within(sidebar).getByText('94.5%')).toBeInTheDocument()
  expect(within(sidebar).getByText('无执行')).toBeInTheDocument()
  expect(within(sidebar).getByText('98%')).toBeInTheDocument()
  expect(within(sidebar).getByRole('button', { name: /新建迭代/ })).toBeInTheDocument()

  expect(paths.filter(path => new URL(path, 'http://localhost').pathname.endsWith('/requirements'))).toEqual([
    '/v1/projects/p1/requirements?page=1&pageSize=20&sprintId=s1',
  ])
  expect(paths.some(path => path.includes('/daily-metrics'))).toBe(false)
  expect(
    paths.filter(path => {
      const { pathname } = new URL(path, 'http://localhost')
      return pathname.endsWith('/bindings') || pathname.endsWith('/software-repositories')
    }),
  ).toEqual([])

  expect(screen.getByRole('heading', { name: '迭代1' })).toBeInTheDocument()
  expect(screen.getByRole('tab', { name: '需求 (21)' })).toHaveAttribute('aria-selected', 'true')
  expect(screen.getByRole('link', { name: '需求1-0' })).toHaveAttribute('href', '/requirements/s1-r1-0')
  expect(screen.getByText('软件仓库 已关联（2）')).toBeInTheDocument()
  expect(screen.getByText('需求说明.docx')).toBeInTheDocument()
})

it('支持左栏切换迭代、重置分页、折叠已完成分组与整栏折叠', async () => {
  const { paths, client } = mount('?sprint=s2')
  await screen.findByText('需求1-0')
  await waitFor(() => expect(client.isFetching()).toBe(0))
  expect(paths).toContain('/v1/projects/p1/requirements?page=1&pageSize=20&sprintId=s2')

  fireEvent.click(document.querySelector('.ant-pagination-item-2')!)
  await screen.findByText('需求2-0')
  expect(paths).toContain('/v1/projects/p1/requirements?page=2&pageSize=20&sprintId=s2')

  const user = userEvent.setup()
  const sidebar = screen.getByRole('complementary', { name: '迭代时间线' })
  await user.click(within(sidebar).getByRole('option', { name: /迭代3/ }))
  await waitFor(() => expect(paths).toContain('/v1/projects/p1/requirements?page=1&pageSize=20&sprintId=s3'))
  expect(paths).not.toContain('/v1/projects/p1/requirements?page=2&pageSize=20&sprintId=s3')

  // 折叠已完成分组
  await user.click(within(sidebar).getByRole('button', { name: /已完成 \(1\)/ }))
  expect(within(sidebar).queryByText('迭代3')).not.toBeInTheDocument()

  // 折叠整个左栏到窄轨
  await user.click(within(sidebar).getByRole('button', { name: '折叠迭代栏' }))
  expect(within(sidebar).getByRole('button', { name: '展开迭代栏' })).toBeInTheDocument()
  expect(within(sidebar).getByRole('listbox', { name: '迭代快捷切换' })).toBeInTheDocument()
  await user.click(within(sidebar).getByRole('button', { name: '展开迭代栏' }))
  expect(within(sidebar).getByRole('listbox', { name: '迭代列表' })).toBeInTheDocument()
})

it('在右栏切换至质量看板加载四层统计与报告工具栏，并可切回需求管理', async () => {
  mount()
  await screen.findByText('需求1-0')
  const user = userEvent.setup()
  await user.click(screen.getByRole('tab', { name: '质量看板' }))

  expect(await screen.findByLabelText('迭代核心指标')).toBeInTheDocument()
  expect(screen.getByText('测试执行概览')).toBeInTheDocument()
  expect(screen.getByText('缺陷风险画像')).toBeInTheDocument()
  expect(screen.getByText('趋势历史')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: /更新数据/ })).toBeInTheDocument()
  expect(screen.getByRole('button', { name: '报告历史' })).toBeInTheDocument()
  expect(screen.getByRole('button', { name: /生成测试报告/ })).toBeInTheDocument()

  await user.click(screen.getByRole('button', { name: /切到需求管理/ }))
  expect(await screen.findByText('需求1-0')).toBeInTheDocument()
  expect(screen.getByRole('tab', { name: '需求 (21)' })).toHaveAttribute('aria-selected', 'true')
})

it('列表编辑缺失原文时允许切换 Word，旧下载结果不再阻塞保存', async () => {
  let reject!: (error: Error) => void
  vi.spyOn(api, 'downloadRequirementDocument').mockReturnValue(new Promise((_, no) => { reject = no }))
  const replace = vi.spyOn(api, 'replaceRequirementDocument').mockResolvedValue({ name: '更新需求', documentType: 'docx' })
  const update = vi.spyOn(api, 'updateRequirement')
  const { client } = mount('?sprint=s1', 'richtext')
  const generationKeys = [
    ['generationChain', 's1-r1-0', 'overview'],
    ['candidateWorkflow', 's1-r1-0', 'function', 'detailed_cases', 'list', 1],
    ['profileCandidateCurrent', 's1-r1-0'],
  ]
  generationKeys.forEach(key => client.setQueryData(key, '替换前的结果'))
  const unrelated = ['candidateWorkflow', 's1-r1-1', 'function', 'detailed_cases', 'list', 1]
  client.setQueryData(unrelated, '相邻需求的结果')
  const user = userEvent.setup()
  await screen.findByText('需求1-0')
  await user.click(screen.getAllByRole('button', { name: '编辑需求' })[0])
  await user.click(screen.getByRole('combobox', { name: '需求文档类型' }))
  await user.click(screen.getByText('Word', { selector: '.ant-select-item-option-content' }))
  await act(async () => reject(new Error('旧源文件缺失')))
  expect(screen.queryByText(/旧源文件缺失/)).not.toBeInTheDocument()
  const file = new File(['docx fixture'], 'replacement.docx')
  fireEvent.change(document.querySelector('input[type="file"]')!, { target: { files: [file] } })
  await user.clear(screen.getByLabelText('需求名称'))
  await user.type(screen.getByLabelText('需求名称'), '更新需求')
  await user.click(screen.getByRole('button', { name: '保存' }))
  await waitFor(() => expect(replace).toHaveBeenCalledWith('s1-r1-0', expect.objectContaining({ name: '更新需求', documentType: 'word', file })))
  await waitFor(() => generationKeys.forEach(key => expect(client.getQueryData(key)).toBeUndefined()))
  expect(client.getQueryData(unrelated)).toBe('相邻需求的结果')
  expect(update).not.toHaveBeenCalled()
})

it('无迭代时刷新只读取迭代，不查询整个项目的需求', async () => {
  const { paths } = mount('', 'word', true)
  await screen.findByText('请先创建迭代，再添加需求')
  const before = paths.filter(path => path.endsWith('/sprints')).length
  await userEvent.click(screen.getByRole('button', { name: /刷新/ }))
  await waitFor(() => expect(paths.filter(path => path.endsWith('/sprints'))).toHaveLength(before + 1))
  expect(paths.some(path => path.includes('/requirements'))).toBe(false)
})
