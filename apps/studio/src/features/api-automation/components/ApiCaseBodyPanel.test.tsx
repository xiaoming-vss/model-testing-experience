import type { TemplatesProps } from '@/features/api-automation/components/apiCaseEditorProps'
import { ApiCaseBodyPanel } from '@/features/api-automation/components/ApiCaseBodyPanel'
import type { ApiCaseFile } from '@/features/api-automation/types'
import { uploadStoredFile } from '@/shared/api/files'
import { TestThemeProvider as ThemeProvider } from '@/test/TestThemeProvider'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Form } from 'antd'
import { afterEach, expect, it, vi } from 'vitest'

vi.mock('@/shared/api/files', () => ({ uploadStoredFile: vi.fn() }))

/*
 * 请求体面板按设计稿改成「类型胶囊条 + 动作条 + 编辑器 + 状态条」，
 * 这组测试锁住类型切换与状态条的两条结论：JSON 合法性、内容大小。
 */

vi.mock('@/shared/utils/feedback', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/shared/utils/feedback')>()),
  message: { success: vi.fn(), warning: vi.fn(), error: vi.fn(), info: vi.fn() },
}))

const templates: TemplatesProps = {
  setEnvVarInputRef: vi.fn(),
  renderEnvVarPicker: ({ trigger }) => <>{trigger}</>,
  insertTemplateText: vi.fn(),
  bodyJsonEditorRef: { current: null },
  insertTemplateTextIntoJson: vi.fn(),
  handleFormatBodyJson: vi.fn(),
  handleCompressBodyJson: vi.fn(),
}

type CaseFormValues = {
  bodyType: string
  bodyJson: string
  files?: ApiCaseFile[]
}

function renderPanel(
  bodyType: 'none' | 'json' | 'form' | 'raw' | 'multipart',
  bodyJson = '',
  files: ApiCaseFile[] = [],
) {
  const formRef: { current: ReturnType<typeof Form.useForm<CaseFormValues>>[0] | null } = { current: null }

  function Harness() {
    const [form] = Form.useForm<CaseFormValues>()
    formRef.current = form
    const watchedBodyType = Form.useWatch('bodyType', form)

    return (
      <Form form={form} initialValues={{ bodyType, bodyJson, files }}>
        <ApiCaseBodyPanel
          bodyType={(watchedBodyType ?? bodyType) as 'none'}
          templates={templates}
          projectId="project-1"
        />
      </Form>
    )
  }

  render(
    <ThemeProvider>
      <Harness />
    </ThemeProvider>,
  )

  return formRef
}

afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

it('状态条给出 JSON 结论与内容大小', async () => {
  renderPanel('json', '{"code":200}')

  expect(await screen.findByText('无语法错误')).toBeInTheDocument()
  expect(screen.getByText('JSON 合法')).toBeInTheDocument()
  expect(screen.getByText('大小: 12 B')).toBeInTheDocument()
  expect(screen.getByText('格式: JSON')).toBeInTheDocument()
})

it('请求体不是合法 JSON 时状态条与徽标都报错', async () => {
  renderPanel('json', '{"code":')

  expect(await screen.findByText('存在语法错误')).toBeInTheDocument()
  expect(screen.getByText('JSON 语法错误')).toBeInTheDocument()
})

it('点击类型胶囊写回表单的 bodyType', async () => {
  const formRef = renderPanel('json', '{}')
  const user = userEvent.setup()

  await user.click(screen.getByRole('tab', { name: 'raw' }))

  await waitFor(() => expect(formRef.current?.getFieldValue('bodyType')).toBe('raw'))
})

it('非 JSON 类型隐藏 JSON 专属动作，状态条只报大小与编码', async () => {
  renderPanel('raw', '')

  expect(await screen.findByText('无需校验')).toBeInTheDocument()
  expect(screen.queryByText('JSON 合法')).toBeNull()
  expect(screen.queryByRole('button', { name: /插入变量/ })).toBeNull()
  expect(screen.getByText('编码: UTF-8')).toBeInTheDocument()
})

it('表单请求体用键值表写回 JSON 对象', async () => {
  const formRef = renderPanel('form', '{}')
  const user = userEvent.setup()
  await user.click(screen.getByRole('button', { name: /添加字段/ }))
  await user.type(screen.getByLabelText('表单字段名1'), 'name')
  await user.type(screen.getByLabelText('表单字段值1'), 'alice')
  await waitFor(() => expect(JSON.parse(formRef.current?.getFieldValue('bodyJson') ?? '{}')).toEqual({ name: 'alice' }))
})

it('multipart 文件字段先占位，添加后可等待绑定', async () => {
  const formRef = renderPanel('multipart', '', [])
  const user = userEvent.setup()

  expect(await screen.findByText('还没有文件字段')).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: /添加文件字段/ }))

  await waitFor(() => expect(formRef.current?.getFieldValue('files')).toEqual([
    { field: 'file', fileId: '' },
  ]))
  expect(screen.getByText('待绑定测试文件')).toBeInTheDocument()
  expect(screen.getByLabelText('文件字段名1')).toHaveValue('file')
})

it('切换类型胶囊到 multipart 时显示文件字段编辑器', async () => {
  const formRef = renderPanel('json', '{}')
  const user = userEvent.setup()

  await user.click(screen.getByRole('tab', { name: 'multipart/form-data' }))

  await waitFor(() => expect(formRef.current?.getFieldValue('bodyType')).toBe('multipart'))
  expect(await screen.findByText('文件字段')).toBeInTheDocument()
})

it('选择本地文件后写入 fileId 与文件元数据', async () => {
  const formRef = renderPanel('multipart', '', [{ field: 'file', fileId: '' }])
  vi.mocked(uploadStoredFile).mockResolvedValue('file-1')
  const file = new File([new Uint8Array([1, 2, 3])], 'payload.bin', {
    type: 'application/octet-stream',
  })

  const input = document.querySelector('input[type="file"]') as HTMLInputElement
  fireEvent.change(input, { target: { files: [file] } })

  await waitFor(() => expect(formRef.current?.getFieldValue('files')).toEqual([
    {
      field: 'file',
      fileId: 'file-1',
      filename: 'payload.bin',
      contentType: 'application/octet-stream',
      size: 3,
    },
  ]))
  expect(uploadStoredFile).toHaveBeenCalledWith('project-1', file, 'api_case_file')
  expect(screen.queryByText('待绑定测试文件')).toBeNull()
})
