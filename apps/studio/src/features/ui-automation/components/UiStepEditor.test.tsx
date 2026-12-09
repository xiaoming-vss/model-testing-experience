import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Button, Form } from 'antd'
import { useState } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { seedOwnerProject } from '@/test/projectAccess'
import type { UiTestStepFormValue } from '../utils/uiTestCaseEditor'
import { UiStepEditor } from './UiStepEditor'

function Harness({
  initialSteps,
  initialSelected = 0,
  onFinish = vi.fn(),
  onFinishFailed = vi.fn(),
}: {
  initialSteps: UiTestStepFormValue[]
  initialSelected?: number
  onFinish?: (values: { steps: UiTestStepFormValue[] }) => void
  onFinishFailed?: (errorInfo: { errorFields: Array<{ name: (string | number)[]; errors: string[] }> }) => void
}) {
  const [form] = Form.useForm<{ steps: UiTestStepFormValue[] }>()
  const [selectedStepIndex, setSelectedStepIndex] = useState(initialSelected)
  const [activeTab, setActiveTab] = useState<'basic' | 'extract'>('basic')
  const watchedSteps = Form.useWatch('steps', { form, preserve: true }) ?? initialSteps

  return (
    <Form
      form={form}
      initialValues={{ steps: initialSteps }}
      onFinish={onFinish}
      onFinishFailed={onFinishFailed}
    >
      <button type="button" onClick={() => setSelectedStepIndex(0)}>切到步骤1</button>
      <button type="button" onClick={() => setSelectedStepIndex(1)}>切到步骤2</button>
      <UiStepEditor
        projectId="project-1"
        watchedSteps={watchedSteps}
        selectedStepIndex={selectedStepIndex}
        activeTab={activeTab}
        onTabChange={setActiveTab}
        can={() => true}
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
  it('renders only the selected step controls without collapsed list or drag affordances', () => {
    const { container, client } = renderHarness({
      initialSteps: [
        { stepName: '打开首页', keyword: 'open', operationValue: '{{baseUrl}}/home', enabled: true },
        { stepName: '点击登录', keyword: 'click', locatorType: 'css', locatorValue: '#login', enabled: true },
      ],
    })

    const cards = container.querySelectorAll('.ui-test-case-step-card')
    expect(cards).toHaveLength(2)
    expect(cards[0]).not.toHaveAttribute('hidden')
    expect(cards[1]).toHaveAttribute('hidden')

    expect(screen.getAllByPlaceholderText('点击输入步骤名称')).toHaveLength(1)
    expect(screen.getByDisplayValue('打开首页')).toBeInTheDocument()
    expect(screen.queryByDisplayValue('点击登录')).not.toBeInTheDocument()

    // Collapsed/list/drag dead affordances are removed.
    expect(container.querySelector('.ui-wb-step-grip')).toBeNull()
    expect(container.querySelector('.ui-test-case-step-toggle')).toBeNull()
    expect(container.querySelector('.ui-wb-step-summary')).toBeNull()
    expect(container.querySelector('.ui-test-case-step-field-note')).toBeNull()
    expect(container.querySelector('.ui-test-case-step-footer')).toBeNull()
    expect(container.querySelector('[draggable="true"]')).toBeNull()
    client.clear()
  })

  it('keeps hidden field registration and validates unselected steps on submit', async () => {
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

  it('switches the selected step while preserving values of hidden steps', async () => {
    const user = userEvent.setup()
    const onFinish = vi.fn()
    const { client } = renderHarness({
      initialSteps: [
        { stepName: '打开首页', keyword: 'open', operationValue: '{{baseUrl}}/home', enabled: true },
        { stepName: '点击登录', keyword: 'click', locatorType: 'css', locatorValue: '#login', enabled: true },
      ],
      onFinish,
    })

    const step1Name = screen.getByPlaceholderText('点击输入步骤名称')
    await user.clear(step1Name)
    await user.type(step1Name, '打开登录页')

    await user.click(screen.getByRole('button', { name: '切到步骤2' }))
    expect(await screen.findByDisplayValue('点击登录')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: '提交校验' }))
    await waitFor(() => expect(onFinish).toHaveBeenCalledTimes(1))
    expect(onFinish.mock.calls[0][0].steps).toEqual([
      expect.objectContaining({ stepName: '打开登录页', keyword: 'open', operationValue: '{{baseUrl}}/home' }),
      expect.objectContaining({ stepName: '点击登录', keyword: 'click', locatorType: 'css', locatorValue: '#login' }),
    ])
    client.clear()
  })
})
