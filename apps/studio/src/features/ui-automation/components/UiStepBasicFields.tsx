import { Form, Input, Select, type FormListFieldData, type InputRef } from 'antd'
import type { JSX } from 'react'
import { uiTestComparatorOptions, uiTestKeywordOptions, uiTestLocatorTypeOptions } from '../config/stepConfig'
import type { UiTemplateFieldKey } from '../utils/detailView'
import { buildUiStepRowView } from '../utils/stepRowView'
import {
  validateBaseUrlSlash,
  validateStepComparator,
  validateStepKeyword,
  validateStepLocatorType,
  validateStepLocatorValue,
  validateStepOperationValue,
} from '../utils/stepValidators'
import type { UiTestStepFormValue } from '../utils/uiTestCaseEditor'
import { UiElementPicker } from './UiElementPicker'
import { UiStepTestDataItem } from './UiStepTestDataField'

type Props = {
  projectId: string
  repositoryId?: string | null
  field: FormListFieldData
  index: number
  step?: UiTestStepFormValue
  compact: boolean
  hidden: boolean
  writable: boolean
  onSelectElement?: (index: number, locatorType: string, locatorValue: string) => void
  renderTemplatePickerLabel: (stepIndex: number, fieldKey: UiTemplateFieldKey, label: string) => JSX.Element
  bindTemplateInputRef: (stepIndex: number, fieldKey: UiTemplateFieldKey) => (instance: InputRef | null) => void
}

export function UiStepBasicFields({
  projectId,
  repositoryId,
  field,
  index,
  step,
  compact,
  hidden,
  writable,
  onSelectElement,
  renderTemplatePickerLabel,
  bindTemplateInputRef,
}: Props) {
  const { key: _key, ...fieldProps } = field
  const {
    requiresLocator: stepRequiresLocator,
    usesComparator: stepUsesComparator,
    showLocatorFields,
    showOperationField,
    showLocatorTypeField,
    operationFieldLabel,
    operationFieldPlaceholder,
  } = buildUiStepRowView(step)

  return (
    <div className="grid grid-cols-1 gap-3" hidden={hidden}>
      <div
        className={`grid items-start gap-3.5 max-[1280px]:grid-cols-2 ${
          stepUsesComparator ? 'grid-cols-[minmax(200px,1.2fr)_220px_minmax(180px,1fr)]' : 'grid-cols-[minmax(240px,1.4fr)_240px]'
        }`}
      >
        <Form.Item
          {...fieldProps}
          noStyle={compact}
          name={[field.name, 'stepName']}
          label="步骤名称"
          className="mb-0"
          rules={[{ required: true, whitespace: true, message: '请输入步骤名称' }]}
        >
          {compact ? null : <Input placeholder="点击输入步骤名称" maxLength={120} />}
        </Form.Item>
        <Form.Item
          {...fieldProps}
          noStyle={compact}
          name={[field.name, 'keyword']}
          label="关键字"
          className="mb-0"
          rules={[{ required: true, message: '请选择步骤关键字' }, { validator: validateStepKeyword }]}
        >
          {compact ? null : (
            <Select showSearch placeholder="请选择关键字" options={uiTestKeywordOptions} optionFilterProp="label" />
          )}
        </Form.Item>
        <Form.Item
          {...fieldProps}
          noStyle={compact}
          name={[field.name, 'comparator']}
          label="比较器"
          hidden={!compact && !stepUsesComparator}
          className="mb-0"
          dependencies={[['steps', field.name, 'keyword']]}
          rules={[({ getFieldValue }) => ({ validator: validateStepComparator(getFieldValue, field.name) })]}
        >
          {compact ? null : <Select placeholder="请选择比较器" options={uiTestComparatorOptions} />}
        </Form.Item>
      </div>

      <div className="grid grid-cols-[150px_minmax(240px,1.4fr)_minmax(200px,1fr)] items-start gap-3.5 max-[1280px]:grid-cols-1">
        <Form.Item
          {...fieldProps}
          noStyle={compact}
          name={[field.name, 'locatorType']}
          label="定位方式"
          hidden={!compact && !showLocatorTypeField}
          className="mb-0"
          dependencies={[['steps', field.name, 'keyword']]}
          rules={[({ getFieldValue }) => ({ validator: validateStepLocatorType(getFieldValue, field.name) })]}
        >
          {compact ? null : (
            <Select
              showSearch
              placeholder={stepRequiresLocator ? '请选择定位方式' : '按需选择定位方式'}
              options={uiTestLocatorTypeOptions}
              optionFilterProp="label"
              allowClear={!stepRequiresLocator}
            />
          )}
        </Form.Item>

        <Form.Item
          {...fieldProps}
          noStyle={compact}
          name={[field.name, 'locatorValue']}
          label={
            <span className="inline-flex w-full items-center justify-between gap-2">
              <span>定位值</span>
              {writable && onSelectElement ? (
                <UiElementPicker repositoryId={repositoryId} onSelect={(type, value) => onSelectElement(index, type, value)} />
              ) : null}
            </span>
          }
          hidden={!compact && !showLocatorFields}
          className="mb-0"
          dependencies={[['steps', field.name, 'keyword']]}
          rules={[({ getFieldValue }) => ({ validator: validateStepLocatorValue(getFieldValue, field.name) })]}
        >
          {compact ? null : (
            <Input
              ref={bindTemplateInputRef(field.name, 'locatorValue')}
              suffix={renderTemplatePickerLabel(field.name, 'locatorValue', '')}
              placeholder={stepRequiresLocator ? '例如：#username' : '按需填写'}
              maxLength={400}
            />
          )}
        </Form.Item>

        {step?.keyword === 'upload_file' ? (
          <UiStepTestDataItem index={field.name} compact={compact} projectId={projectId} disabled={!writable} />
        ) : null}

        <Form.Item
          {...fieldProps}
          noStyle={compact}
          name={[field.name, 'operationValue']}
          label={<span title={operationFieldLabel}>{step?.keyword === 'open' ? '页面 URL' : operationFieldLabel || '操作值'}</span>}
          hidden={!compact && !showOperationField}
          className={`mb-0 ${!showLocatorFields ? 'col-span-full' : ''}`}
          dependencies={[['steps', field.name, 'keyword']]}
          rules={[
            { warningOnly: true, validator: validateBaseUrlSlash },
            ({ getFieldValue }) => ({ validator: validateStepOperationValue(getFieldValue, field.name) }),
          ]}
        >
          {compact ? null : (
            <Input
              ref={bindTemplateInputRef(field.name, 'operationValue')}
              suffix={renderTemplatePickerLabel(field.name, 'operationValue', '')}
              placeholder={operationFieldPlaceholder}
              maxLength={400}
            />
          )}
        </Form.Item>
      </div>
    </div>
  )
}
