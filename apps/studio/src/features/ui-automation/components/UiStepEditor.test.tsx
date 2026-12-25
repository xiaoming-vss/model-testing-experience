import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Button, Form } from 'antd'
import { useState } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { seedOwnerProject } from '@/test/projectAccess'
import type { UiStepTab } from '../hooks/useUiCaseSteps'
import type { UiTestStepFormValue } from '../utils/uiTestCaseEditor'
import { UiStepEditor } from './UiStepEditor'

function Harness({
  initialSteps,
  initialExpanded = [0],
  onFinish = vi.fn(),
  onFinishFailed = vi.fn(),
  onReorder = vi.fn(),
}: {
  initialSteps: UiTestStepFormValue[]
  initialExpanded?: number[]
  onFinish?: (values: { steps: UiTestStepFormValue[] }) => void
  onFinishFailed?: (errorInfo: { errorFields: Array<{ name: (string | number)[]; errors: string[] }> }) => void
  onReorder?: (fromIndex: number, toIndex: number) => void
}) {
  const [form] = Form.useForm<{ steps: UiTestStepFormValue[] }>()
  const [expandedIndices, setExpandedIndices] = useState<Set<number>>(() => new Set(initialExpanded))
  const [stepTabs, setStepTabs] = useState<Record<number, UiStepTab>>({})
  const watchedSteps = Form.useWatch('steps', { form, preserve: true }) ?? initialSteps

  function toggleExpand(index: number) {
    setExpandedIndices((prev) => {
      const next = new Set(prev)
      if (next.has(index)) next.delete(index)
      else next.add(index)
      return next
    })
  }

  return (
    <Form
      form={form}
      initialValues={{ steps: initialSteps }}
      onFinish={onFinish}
      onFinishFailed={onFinishFailed}
    >
      <UiStepEditor
        projectId="project-1"
        watchedSteps={watchedSteps}
        expandedIndices={expandedIndices}
        onToggleExpand={toggleExpand}
        stepTabs={stepTabs}
        onTabChange={(idx, tab) => setStepTabs((prev) => ({ ...prev, [idx]: tab }))}
        can={() => true}
        onReorder={onReorder}
        removeStep={(remove, index) => remove(index)}
        renderTemplatePickerLabel={(_stepIndex, _fieldKey, label) => <span>{label}</span>}
        bindTemplateInputRef={() => () => undefined}
      />
      <Button htmlType="submit">提交校验</Button>
    </Form>
  )
}

function renderHarness(props: Parameters<typeof Harness>[0]) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  seedOwnerProject(client)
  const rendered = render(
    <QueryClientProvider client={client}>
      <Harness {...props} />
    </QueryClientProvider>,
  )
  return { ...rendered, client }
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('UiStepEditor', () => {
  it('renders accordion rows with drag handles and expands only selected rows', () => {
    const { container, client } = renderHarness({
      initialSteps: [
        { stepName: '打开首页', keyword: 'open', operationValue: '{{baseUrl}}/home', enabled: true },
        { stepName: '点击登录', keyword: 'click', locatorType: 'css', locatorValue: '#login', enabled: true },
      ],
    })

    const rows = container.querySelectorAll('[data-step-index]')
    expect(rows).toHaveLength(2)
    expect(rows[0]).toHaveAttribute('draggable', 'true')
    expect(rows[1]).toHaveAttribute('draggable', 'true')

    expect(screen.getAllByPlaceholderText('点击输入步骤名称')).toHaveLength(1)
    expect(screen.getByDisplayValue('打开首页')).toBeInTheDocument()
    expect(screen.queryByDisplayValue('点击登录')).not.toBeInTheDocument()
    expect(within(rows[1] as HTMLElement).getByText('点击登录')).toBeInTheDocument()
    expect(within(rows[1] as HTMLElement).getByText('css=#login')).toBeInTheDocument()
    client.clear()
  })

  it('keeps collapsed field registration and validates collapsed steps on submit', async () => {
    const user = userEvent.setup()
    const onFinish = vi.fn()
    const onFinishFailed = vi.fn()
    const { client } = renderHarness({
      initialSteps: [
        { stepName: '打开首页', keyword: 'open', operationValue: '{{baseUrl}}/home', enabled: true },
        { stepName: '', keyword: 'click', locatorType: 'css', locatorValue: '', enabled: true },
      ],
      onFinish,
      onFinishFailed,
    })

    await user.click(screen.getByRole('button', { name: '提交校验' }))

    await waitFor(() => expect(onFinishFailed).toHaveBeenCalledTimes(1))
    expect(onFinish).not.toHaveBeenCalled()
    const errorPaths = onFinishFailed.mock.calls[0][0].errorFields.map((item: { name: (string | number)[] }) => item.name)
    expect(errorPaths).toContainEqual(['steps', 1, 'stepName'])
    expect(errorPaths).toContainEqual(['steps', 1, 'locatorValue'])
    client.clear()
  })

  it('expands another step in place while preserving edits on collapsed steps', async () => {
    const user = userEvent.setup()
    const onFinish = vi.fn()
    const { container, client } = renderHarness({
      initialSteps: [
        { stepName: '打开首页', keyword: 'open', operationValue: '{{baseUrl}}/home', enabled: true },
        { stepName: '点击登录', keyword: 'click', locatorType: 'css', locatorValue: '#login', enabled: true },
      ],
      onFinish,
    })

    const step1Name = screen.getByPlaceholderText('点击输入步骤名称')
    await user.clear(step1Name)
    await user.type(step1Name, '打开登录页')

    const secondRow = container.querySelector('[data-step-index="1"]') as HTMLElement
    await user.click(within(secondRow).getByText('点击登录'))
    expect(await screen.findByDisplayValue('点击登录')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: '提交校验' }))
    await waitFor(() => expect(onFinish).toHaveBeenCalledTimes(1))
    expect(onFinish.mock.calls[0][0].steps).toEqual([
      expect.objectContaining({ stepName: '打开登录页', keyword: 'open', operationValue: '{{baseUrl}}/home' }),
      expect.objectContaining({ stepName: '点击登录', keyword: 'click', locatorType: 'css', locatorValue: '#login' }),
    ])
    client.clear()
  })

  it('triggers onReorder when dragging one step onto another', () => {
    const onReorder = vi.fn()
    const { container, client } = renderHarness({
      initialSteps: [
        { stepName: '步骤一', keyword: 'open', operationValue: '{{baseUrl}}/1', enabled: true },
        { stepName: '步骤二', keyword: 'click', locatorType: 'css', locatorValue: '#b', enabled: true },
      ],
      onReorder,
    })
    const first = container.querySelector('[data-step-index="0"]') as HTMLElement
    const second = container.querySelector('[data-step-index="1"]') as HTMLElement
    vi.spyOn(second, 'getBoundingClientRect').mockReturnValue({
      top: 100, bottom: 140, left: 0, right: 500, width: 500, height: 40, x: 0, y: 100, toJSON: () => ({}),
    })

    fireEvent.dragStart(first, { dataTransfer: { effectAllowed: '' } })
    fireEvent.dragOver(second, { clientY: 135 })
    fireEvent.drop(second, { clientY: 135 })

    expect(onReorder).toHaveBeenCalledWith(0, 1)
    client.clear()
  })
})
