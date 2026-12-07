import { Form } from 'antd'
import { TestDataPickerButton } from '@/shared/components/files/TestDataPicker'
import type { UiTestStepFormValue } from '../utils/uiTestCaseEditor'

function UiStepTestDataField({ projectId, disabled, value, onChange }: {
  projectId: string
  disabled: boolean
  value?: UiTestStepFormValue['testDataFile']
  onChange?: (value: NonNullable<UiTestStepFormValue['testDataFile']>) => void
}) {
  return <div className="flex flex-wrap items-center gap-x-2 gap-y-1.5">
    {value?.fileId ? <span className="[overflow-wrap:anywhere]">
      {value.filename || value.fileId}{value.testDataVersion ? ` · v${value.testDataVersion}` : ''}
    </span> : null}
    <TestDataPickerButton projectId={projectId} disabled={disabled} currentFileId={value?.fileId}
      onSelect={file => onChange?.({ fileId: file.fileId, filename: file.filename, testDataVersion: file.number })} />
  </div>
}

export function UiStepTestDataItem({ index, compact, projectId, disabled }: {
  index: number
  compact: boolean
  projectId: string
  disabled: boolean
}) {
  return <Form.Item name={[index, 'testDataFile']} hidden={compact} className="col-span-full"
    label="测试文件" rules={[{ required: true, message: '请选择测试文件版本' }]}>
    <UiStepTestDataField projectId={projectId} disabled={disabled} />
  </Form.Item>
}
