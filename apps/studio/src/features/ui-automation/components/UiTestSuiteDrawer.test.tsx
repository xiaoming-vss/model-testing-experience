import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { seedOwnerProject } from '@/test/projectAccess'
import { Form } from 'antd'
import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { UiTestSuiteDrawer, type UiTestSuiteFormValues } from './UiTestSuiteDrawer'

function DrawerHarness() {
  const [form] = Form.useForm<UiTestSuiteFormValues>()

  return (
    <UiTestSuiteDrawer
      title="新建 UI测试集"
      open
      form={form}
      loading={false}
      error={null}
      onClose={vi.fn()}
      onFinish={vi.fn()}
    />
  )
}

afterEach(cleanup)

describe('UiTestSuiteDrawer', () => {
  it('项目级测试集不再选择需求', async () => {
    const client = new QueryClient()
    seedOwnerProject(client)
    render(<QueryClientProvider client={client}><DrawerHarness /></QueryClientProvider>)

    expect(await screen.findByLabelText('测试集名称')).toBeInTheDocument()
    expect(screen.queryByText('所属需求')).toBeNull()
  })
})
