import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { notify } from '@/shared/utils/toast'
import { normalizeApiConfigCases } from '../../utils/apiConfigDiagram'
import { ApiCandidateResultView, ApiConfigDiagramView } from '.'

vi.mock('@/shared/utils/toast', () => ({ notify: { success: vi.fn(), error: vi.fn() } }))

afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

const loginCase = {
  method: 'POST',
  path: '/v1/login',
  headers: { 'Content-Type': 'application/json # [可选]' },
  json: {
    name: 'string (必传) # 用户名',
    password: 'string (必传)',
    authMethod: 'string (可选, enum:local|ldap, default:local)',
  },
  response: {
    code: 'integer (default:0)',
    data: {
      accessToken: 'string # [关键提取] 用于后续操作传参',
      mustChangePassword: 'boolean (default:false)',
    },
    message: 'string (default:ok)',
  },
}

const extraction = JSON.stringify({ login: loginCase })

const multiExtraction = JSON.stringify({
  login: loginCase,
  create_slice: {
    name: '创建语义切片任务',
    method: 'POST',
    path: '/v1/videos/{{videoId}}/semantic-slices',
    headers: { Authorization: 'Bearer {{token}} # [必传]' },
    path_params: { videoId: 'string (必传)' },
    json: { segments: 'array (必传)', depthSwitch: 'boolean (可选, default:false)' },
    response: { code: 'integer (default:0)', data: { taskId: 'string # [关键提取] 轮询任务状态' } },
  },
})

const candidate = JSON.stringify({
  cases: [{
    name: '登录',
    method: 'POST',
    path: '/v1/login',
    headers: { Authorization: 'Bearer {{token}}' },
    extractRules: [{ name: 'token', sourceExpr: '$.data.token' }],
    assertRules: [{ name: '状态码', comparator: 'eq', expectedValue: 200 }],
  }],
})

describe('ApiConfigDiagramView', () => {
  it('按接口展示请求/响应字段、约束与关键提取', () => {
    render(<ApiConfigDiagramView content={extraction} />)

    expect(screen.getByRole('heading', { name: 'login' })).toBeInTheDocument()
    expect(screen.getByLabelText('1 个接口')).toBeInTheDocument()
    expect(screen.getByRole('group', { name: '请求字段 4' })).toBeInTheDocument()
    expect(screen.getByRole('group', { name: '响应字段 4' })).toBeInTheDocument()
    expect(screen.getByRole('group', { name: '认证头 0' })).toBeInTheDocument()
    expect(screen.getByRole('group', { name: '关键提取 1' })).toBeInTheDocument()
    expect(screen.getAllByText('/v1/login').length).toBeGreaterThan(0)

    const headers = screen.getByRole('table', { name: '请求头字段' })
    expect(within(headers).getByText('Content-Type')).toBeInTheDocument()
    expect(within(headers).getByText('application/json')).toBeInTheDocument()
    expect(within(headers).getByText('可选')).toBeInTheDocument()

    const body = screen.getByRole('table', { name: 'Body 字段' })
    expect(within(body).getByText('name')).toBeInTheDocument()
    expect(within(body).getByText('用户名')).toBeInTheDocument()
    expect(within(body).getByText('authMethod')).toBeInTheDocument()
    expect(within(body).getByText('默认')).toBeInTheDocument()
    expect(within(body).getByText('枚举')).toBeInTheDocument()
    expect(within(body).getByText('local|ldap')).toBeInTheDocument()

    const response = screen.getByRole('table', { name: '响应字段' })
    expect(within(response).getByText('data')).toBeInTheDocument()
    expect(within(response).getByText('accessToken')).toBeInTheDocument()
    expect(within(response).getByText('关键提取')).toBeInTheDocument()
    expect(within(response).getByText('用于后续操作传参')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'data.accessToken' })).toBeInTheDocument()
    expect(screen.queryByText('提取规则')).not.toBeInTheDocument()
    expect(screen.queryByText('断言规则')).not.toBeInTheDocument()
  })

  it('支持对象字段收起与展开', async () => {
    render(<ApiConfigDiagramView content={extraction} />)
    const user = userEvent.setup()

    await user.click(screen.getByRole('button', { name: '收起 data' }))
    expect(screen.queryByText('accessToken', { exact: true })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: '展开 data' })).toHaveAttribute('aria-expanded', 'false')

    await user.click(screen.getByRole('button', { name: '展开 data' }))
    expect(screen.getByText('accessToken', { exact: true })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '收起 data' })).toHaveAttribute('aria-expanded', 'true')
  })

  it('关键提取可展开祖先字段并定位到响应字段', async () => {
    const originalScrollIntoView = Element.prototype.scrollIntoView
    const scrollIntoView = vi.fn()
    Object.defineProperty(Element.prototype, 'scrollIntoView', { configurable: true, value: scrollIntoView })
    try {
      render(<ApiConfigDiagramView content={extraction} />)
      const user = userEvent.setup()
      await user.click(screen.getByRole('button', { name: '收起 data' }))
      expect(screen.queryByText('accessToken', { exact: true })).not.toBeInTheDocument()

      await user.click(screen.getByRole('button', { name: 'data.accessToken' }))
      await waitFor(() => expect(screen.getByText('accessToken', { exact: true })).toBeInTheDocument())
      expect(scrollIntoView).toHaveBeenCalled()
    } finally {
      if (originalScrollIntoView) Element.prototype.scrollIntoView = originalScrollIntoView
      else Reflect.deleteProperty(Element.prototype, 'scrollIntoView')
    }
  })

  it('支持搜索空态、清除和接口切换', async () => {
    render(<ApiConfigDiagramView content={multiExtraction} />)
    const user = userEvent.setup()
    const search = screen.getByRole('textbox', { name: '搜索接口' })

    await user.type(search, '不存在的接口')
    expect(screen.getByText('没有匹配的接口')).toBeInTheDocument()
    expect(screen.getByLabelText('0 个接口')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: '清除搜索' }))
    expect(search).toHaveValue('')
    expect(screen.getByRole('button', { name: /POST login/ })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /POST 创建语义切片任务/ })).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /POST 创建语义切片任务/ }))
    expect(screen.getByRole('heading', { name: '创建语义切片任务' })).toBeInTheDocument()
    expect(screen.getAllByText('Authorization').length).toBeGreaterThan(0)
    expect(screen.getAllByText('videoId').length).toBeGreaterThan(0)
    expect(screen.getAllByText('token').length).toBeGreaterThan(0)
    expect(screen.getByRole('table', { name: 'Path 字段' })).toBeInTheDocument()
    expect(screen.getByRole('table', { name: 'Body 字段' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'data.taskId' })).toBeInTheDocument()
  })

  it('复制接口路径并反馈结果', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } })
    render(<ApiConfigDiagramView content={extraction} />)

    await userEvent.click(screen.getByRole('button', { name: '复制接口路径' }))
    await waitFor(() => expect(writeText).toHaveBeenCalledWith('/v1/login'))
    expect(notify.success).toHaveBeenCalledWith('接口路径已复制')
  })

  it('候选默认可视化当前用例的变量与提取/断言规则', () => {
    render(<ApiCandidateResultView data={normalizeApiConfigCases(candidate, true)!} />)
    const detail = screen.getByRole('region', { name: '接口详情' })
    expect(within(detail).getByRole('radio', { name: '可视化' })).toBeChecked()
    expect(within(detail).getByText('/v1/login')).toBeInTheDocument()
    expect(within(detail).getAllByText('token').length).toBeGreaterThan(0)
    expect(within(detail).getByText('提取规则')).toBeInTheDocument()
    expect(within(detail).getByText('断言规则')).toBeInTheDocument()
    expect(within(detail).getByText('$.data.token')).toBeInTheDocument()
    expect(within(detail).getByText('状态码')).toBeInTheDocument()
    expect(within(detail).getByText(/产物未提供响应结构/)).toBeInTheDocument()
  })

  it('定位关键字段后改选同接口用例时不把焦点带到新用例的同名字段', async () => {
    const names = ['登录-正向-全参数', '登录-正向-最小参数']
    const content = JSON.stringify({ cases: names.map((name, index) => ({ ...loginCase, name, orderNo: index + 1 })) })
    render(<ApiCandidateResultView data={normalizeApiConfigCases(content, true)!} />)
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'data.accessToken' }))
    expect(document.activeElement).toHaveAttribute('data-field-path', 'data.accessToken')
    const next = screen.getByRole('button', { name: names[1] })
    await user.click(next)
    expect(next).toHaveFocus()
  })

  it('同候选刷新后保留仍存在的用例，消失的用例恢复时不会抢回选择', async () => {
    const rows = ['第一条', '第二条', '第三条'].map((name, index) => ({ ...loginCase, name, orderNo: index + 1 }))
    const show = (cases: typeof rows) => <ApiCandidateResultView data={normalizeApiConfigCases(JSON.stringify({ cases }), true)!} />
    const { rerender } = render(show(rows))
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: '第三条' }))
    rerender(show(rows.slice(1)))
    expect(screen.getByRole('heading', { name: '第三条' })).toBeInTheDocument()
    rerender(show(rows.slice(0, 2)))
    expect(screen.getByRole('heading', { name: '第一条' })).toBeInTheDocument()
    rerender(show(rows))
    expect(screen.getByRole('button', { name: '第一条' })).toHaveAttribute('aria-current', 'true')
    rerender(show([]))
    expect(screen.getByText('暂无候选用例')).toBeVisible()
    expect(screen.getByRole('textbox', { name: '搜索用例名称、路径或方法' })).toHaveFocus()
    rerender(show(rows.slice(1)))
    expect(screen.getByRole('heading', { name: '第二条' })).toBeInTheDocument()
    expect(screen.getByRole('textbox', { name: '搜索用例名称、路径或方法' })).toHaveFocus()
  })

  it('YAML 依赖外部锚点时明确展示整份只读原文', async () => {
    const body = 'shared: &outer { flag: false }\ncases: [{ name: 历史用例, bodyJson: *outer }]'
    render(<ApiCandidateResultView data={normalizeApiConfigCases(body, true)!} />)
    const user = userEvent.setup()
    screen.getByRole('radiogroup', { name: '用例详情视图' }).focus()
    await user.keyboard('{ArrowRight}')
    expect(screen.getByText(/已显示整份原文/)).toBeInTheDocument()
    expect(screen.getByRole('textbox', { name: '候选原文 YAML' })).toHaveAttribute('aria-readonly', 'true')
    expect(screen.queryByRole('button', { name: '复制 YAML' })).not.toBeInTheDocument()
  })

  it('插入无关用例后继续复制所选的同名历史用例', async () => {
    const rows = ['A', 'B'].map((which) => ({ name: '重复历史', method: 'GET', urlTemplate: '/old', bodyJson: { which } }))
    const show = (cases: object[]) => <ApiCandidateResultView data={normalizeApiConfigCases(JSON.stringify({ cases }), true)!} />
    const { rerender } = render(show(rows))
    const user = userEvent.setup()
    await user.click(screen.getAllByRole('button', { name: '重复历史' })[1])
    screen.getByRole('radiogroup', { name: '用例详情视图' }).focus()
    await user.keyboard('{ArrowRight}')
    rerender(show([{ name: '额外条目', method: 'GET', urlTemplate: '/other' }, ...rows]))
    await user.click(screen.getByRole('button', { name: '复制 YAML' }))
    expect(await navigator.clipboard.readText()).toContain('"which":"B"')
  })

  it('列表有焦点时插入用例，按 Enter 仍打开并复制原焦点条目', async () => {
    const rows = ['A', 'B'].map((which) => ({ name: '重复历史', method: 'GET', urlTemplate: '/old', bodyJson: { which } }))
    const show = (cases: object[]) => <ApiCandidateResultView data={normalizeApiConfigCases(JSON.stringify({ cases }), true)!} />
    const { rerender } = render(show(rows))
    const user = userEvent.setup()
    await user.click(screen.getAllByRole('button', { name: '重复历史' })[1])
    screen.getByRole('radiogroup', { name: '用例详情视图' }).focus()
    await user.keyboard('{ArrowRight}')
    screen.getAllByRole('button', { name: '重复历史' })[1].focus()

    rerender(show([{ name: '额外条目', method: 'GET', urlTemplate: '/other' }, ...rows]))
    await user.keyboard('{Enter}')
    await user.click(screen.getByRole('button', { name: '复制 YAML' }))
    expect(await navigator.clipboard.readText()).toContain('"which":"B"')
  })

  it('非选中用例的焦点随调序保留，被筛选后返回搜索', async () => {
    const a = { name: '甲', method: 'GET', urlTemplate: '/old' }
    const b = { ...a, name: '乙' }
    const show = (cases: object) => <ApiCandidateResultView data={normalizeApiConfigCases(JSON.stringify(cases), true)!} />
    const { rerender } = render(show({ a, b }))
    const search = screen.getByRole('textbox', { name: '搜索用例名称、路径或方法' })
    await userEvent.setup().type(search, '/old')
    screen.getByRole('button', { name: '乙' }).focus()

    rerender(show({ b, a }))
    expect(screen.getByRole('button', { name: '乙' })).toHaveFocus()
    expect(screen.getByRole('button', { name: '甲' })).toHaveAttribute('aria-current', 'true')
    rerender(show({ b: { ...b, urlTemplate: '/other' }, a }))
    expect(search).toHaveFocus()
    expect(screen.getByRole('heading', { name: '甲' })).toBeInTheDocument()
  })

  it('必须重选时保留筛选控件的焦点', async () => {
    const make = (which: string) => ({ name: '重复历史', method: 'GET', urlTemplate: '/old', bodyJson: { which } })
    const [a, b, c] = ['A', 'B', 'C'].map(make)
    const show = (cases: object[]) => <ApiCandidateResultView data={normalizeApiConfigCases(JSON.stringify({ cases }), true)!} />
    const { rerender } = render(show([a, b]))
    await userEvent.setup().click(screen.getAllByRole('button', { name: '重复历史' })[1])
    const filter = screen.getByRole('combobox', { name: '场景类型' })
    filter.focus()

    rerender(show([a, c]))
    expect(filter).toHaveFocus()
    expect(screen.getByRole('status')).toHaveTextContent('请重新选择')
    expect(screen.queryByRole('button', { name: '复制 YAML' })).not.toBeInTheDocument()
  })

  it('同名用例无法唯一重绑时停用旧详情，恢复列表焦点并等待主动选择', async () => {
    const make = (which: string) => ({ name: '重复历史', method: 'GET', urlTemplate: '/old', orderNo: 1, bodyJson: { which } })
    const [a, b, c] = ['A', 'B', 'C'].map(make)
    const show = (cases: object[]) => <ApiCandidateResultView data={normalizeApiConfigCases(JSON.stringify({ cases }), true)!} />
    const { rerender } = render(show([a, b]))
    const user = userEvent.setup()
    await user.click(screen.getAllByRole('button', { name: '重复历史' })[1])
    screen.getByRole('radiogroup', { name: '用例详情视图' }).focus()
    await user.keyboard('{ArrowRight}')
    rerender(show([b, a]))
    expect(screen.getAllByRole('button', { name: '重复历史' })[0]).toHaveAttribute('aria-current', 'true')
    rerender(show([a, c]))
    expect(screen.getByRole('status')).toHaveTextContent('请重新选择')
    expect(screen.queryByRole('button', { name: '复制 YAML' })).not.toBeInTheDocument()
    expect(screen.getByRole('textbox', { name: '搜索用例名称、路径或方法' })).toHaveFocus()
    rerender(show([a, b]))
    expect(screen.queryByRole('button', { name: '复制 YAML' })).not.toBeInTheDocument()
    await user.click(screen.getAllByRole('button', { name: '重复历史' })[1])
    await user.click(screen.getByRole('button', { name: '复制 YAML' }))
    expect(await navigator.clipboard.readText()).toContain('"which":"B"')
  })

  it('内容更新时保留有唯一序号的用例，内容完全相同的重复项刷新后需重选', async () => {
    const a = { name: '普通用例', method: 'GET', urlTemplate: '/old', orderNo: 1, bodyJson: { which: 'A' } }
    const b = { ...a, bodyJson: { which: 'B' } }
    const show = (cases: object[]) => <ApiCandidateResultView data={normalizeApiConfigCases(JSON.stringify({ cases }), true)!} />
    const { rerender } = render(show([a]))
    const user = userEvent.setup()
    screen.getByRole('radiogroup', { name: '用例详情视图' }).focus()
    await user.keyboard('{ArrowRight}')
    rerender(show([b]))
    await user.click(screen.getByRole('button', { name: '复制 YAML' }))
    expect(await navigator.clipboard.readText()).toContain('"which":"B"')
    rerender(show([b, b]))
    expect(screen.getByRole('status')).toHaveTextContent('请重新选择')
    await user.click(screen.getAllByRole('button', { name: '普通用例' })[1])
    expect(screen.getByRole('button', { name: '复制 YAML' })).toBeInTheDocument()
    rerender(show([b]))
    expect(screen.queryByRole('button', { name: '复制 YAML' })).not.toBeInTheDocument()
  })

  it('区分空产物与筛选无结果，保留筛选外的当前用例', async () => {
    const user = userEvent.setup()
    const data = normalizeApiConfigCases(`cases:
      - { name: 任务-正向-全参数, method: GET, urlTemplate: /tasks/{id}, orderNo: 1 }
      - { name: 任务-反向-缺少认证头, method: GET, urlTemplate: /tasks/{id}, orderNo: 2, response: {} }
      - { name: 历史用例, method: POST, urlTemplate: /tasks/{id}, orderNo: 3 }
    `.replaceAll('/tasks/{id}', '"/tasks/{id}"'), true)!
    const rendered = render(<ApiCandidateResultView data={data} />)
    const rail = screen.getByRole('complementary', { name: '接口与用例' })
    expect(rail).toHaveTextContent('2 个接口 · 3 条用例')
    await user.selectOptions(within(rail).getByRole('combobox', { name: '场景类型' }), '反向')
    expect(within(rail).getByRole('status')).toHaveTextContent('匹配 1 个接口 · 1 条用例 · 保留当前用例 #1')
    await user.click(within(rail).getByRole('button', { name: '任务-反向-缺少认证头' }))
    expect(screen.getByText('产物提供了空响应对象 {}。')).toBeInTheDocument()
    const search = within(rail).getByRole('textbox', { name: '搜索用例名称、路径或方法' })
    await user.type(search, '没有此用例')
    expect(within(rail).getByText('没有匹配的用例')).toBeInTheDocument()
    await user.click(within(rail).getByRole('button', { name: '清除筛选' }))
    expect(search).toHaveFocus()
    expect(within(rail).getByRole('button', { name: '任务-反向-缺少认证头' })).toHaveAttribute('aria-current', 'true')
    rendered.unmount()
    render(<ApiCandidateResultView data={normalizeApiConfigCases('cases: []', true)!} />)
    expect(screen.getByText('暂无候选用例')).toBeInTheDocument()
  })

  it('无法解析的接口配置也显示空态', () => {
    render(<ApiConfigDiagramView content="not-json" />)
    expect(screen.getByText('当前接口配置无法解析')).toBeInTheDocument()
  })
})
