import { Form, Input, Select } from 'antd'
import type { useUiCaseOptions } from '../hooks/useUiCaseOptions'

export function UiCaseMetadata({ options, disabled }: { disabled?: boolean; options: ReturnType<typeof useUiCaseOptions> }) {
  return <>
    <Form.Item label="用例名称" name="name" rules={[{ required: true, whitespace: true, message: '请输入用例名称' }]}>
      <Input maxLength={120} />
    </Form.Item>
    <Form.Item label="前端应用" name="softwareRepositoryId">
      <Select disabled={disabled} allowClear showSearch={{ optionFilterProp: 'label' }} options={options.repositories} placeholder="选择前端软件仓库" />
    </Form.Item>
    <Form.Item label="业务模块" name="module"><Input maxLength={120} /></Form.Item>
    <Form.Item label="来源需求" name="requirementId">
      <Select disabled={disabled} allowClear showSearch={{ optionFilterProp: 'label' }} options={options.requirements} placeholder="选择来源需求" />
    </Form.Item>
  </>
}
