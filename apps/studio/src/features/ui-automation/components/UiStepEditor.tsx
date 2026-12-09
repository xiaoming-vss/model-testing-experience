import { ProjectActionButton } from '@/domain/projects/components/ProjectActionButton'
import {
  isValidUiIntegerOrVariable,
  isValidUiOpenUrl,
  isValidUiStepComparator,
  isValidUiStepKeyword,
  isValidUiStepLocatorType,
  requiresUiStepLocator,
  uiTestComparatorOptions,
  uiStepSaveSourceOptions,
  uiTestKeywordOptions,
  uiTestLocatorTypeOptions,
  usesUiStepComparator
} from '@/features/ui-automation/config/stepConfig'
import { buildUiStepRowView } from '@/features/ui-automation/utils/stepRowView'
import { type UiTemplateFieldKey } from '@/features/ui-automation/utils/detailView'
import type { UiTestStepFormValue } from '@/features/ui-automation/utils/uiTestCaseEditor'
import { EditOutlined } from '@ant-design/icons'
import type { InputRef } from 'antd'
import { Empty, Form, Input, Select, Tooltip } from 'antd'

import type { ProjectAction } from '@/domain/projects/types'

import { UiStepTestDataItem } from './UiStepTestDataField'
import type { JSX, ReactNode } from 'react'

type Props = {
  projectId: string
  watchedSteps: UiTestStepFormValue[]
  selectedStepIndex: number
  activeTab?: 'basic' | 'extract'
  onTabChange?: (tab: 'basic' | 'extract') => void
  detailActions?: ReactNode
  can: (action: ProjectAction) => boolean
  removeStep: (remove: (index: number | number[]) => void, index: number) => void
  renderTemplatePickerLabel: (stepIndex: number, fieldKey: UiTemplateFieldKey, label: string) => JSX.Element
  bindTemplateInputRef: (stepIndex: number, fieldKey: UiTemplateFieldKey) => (instance: InputRef | null) => void
}

// 步骤编辑器样式由宿主页面引入的 ui-suite.module.css 作用域提供。
export function UiStepEditor({ projectId, watchedSteps, selectedStepIndex, activeTab = 'basic', onTabChange, detailActions, can, removeStep, renderTemplatePickerLabel, bindTemplateInputRef }: Props) {
  // 同一用例内允许跨步骤重名（后写覆盖），编辑器提示第一次写入的步骤号。
  const saveNameOwners = new Map<string, number>()
  watchedSteps.forEach((step, stepIndex) =>
    step.saveTo?.forEach((rule) => {
      const name = rule.name?.trim()
      if (name && !saveNameOwners.has(name)) saveNameOwners.set(name, stepIndex)
    }))

  return (
    <Form.List name="steps">
      {(fields, { remove }) => (
        <>
          {fields.length === 0 ? (
            <div className="ui-test-case-step-empty rounded-[12px] border border-dashed border-[var(--tp-border-soft)] bg-[var(--app-review-surface)] p-[18px]">
              <Empty description="当前还没有步骤，请在流程末尾的「+ 添加步骤」卡片中添加" />
            </div>
          ) : (
            <div className="ui-test-case-step-list flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto pr-0.5">
              {fields.map((field, index) => {
                const { key: fieldKey, ...fieldProps } = field
                const step = watchedSteps[index]
                const {
                  requiresLocator: stepRequiresLocator,
                  usesComparator: stepUsesComparator,
                  showLocatorFields,
                  showOperationField,
                  showLocatorTypeField,
                  operationFieldLabel,
                  operationFieldPlaceholder,
                  locatorValueFieldClass,
                  operationValueFieldClass,
                } = buildUiStepRowView(step)
                // 详情面板一次只显示一个步骤；其余步骤只保留字段注册（noStyle + 无控件），
                // 这样保存时仍校验全部步骤，却不用为每步挂载一整套 Select / Input。
                const compact = selectedStepIndex !== index

                return (
                  <div
                    key={fieldKey}
                    data-step-index={index}
                    hidden={compact}
                    className="ui-test-case-step-card is-detail expanded overflow-visible rounded-none border-0 bg-transparent p-0 shadow-none transition-[border-color,box-shadow] duration-200"
                  >
                    <div className="ui-test-case-step-card-top flex cursor-default items-center justify-between gap-4 px-0 pb-3 pt-0">
                      <div className="ui-test-case-step-card-main min-w-0 flex flex-1 items-center gap-2.5">
                        <div className="ui-test-case-step-card-leading flex flex-none items-center gap-2">
                          <span className="ui-test-case-step-order inline-flex h-6 w-6 flex-none items-center justify-center rounded-[6px] bg-[var(--srf-accent)] p-0 font-[ui-monospace,SFMono-Regular,Menlo,Monaco,Consolas,monospace] text-[11px] font-bold text-[var(--srf-on-accent)]">#{index + 1}</span>
                        </div>
                        <div className="ui-test-case-step-card-title min-w-0 flex flex-1 flex-col gap-1">
                          <div className="ui-test-case-step-title-head flex items-center gap-3">
                            <Form.Item
                              {...fieldProps}
                              noStyle={compact}
                              name={[field.name, 'stepName']}
                              className="ui-test-case-step-title-item mb-0 min-w-0 flex-1"
                              rules={[{ required: true, whitespace: true, message: '请输入步骤名称' }]}
                            >
                              {compact ? null : <Input
                                placeholder="点击输入步骤名称"
                                maxLength={120}
                                className="ui-test-case-step-title-input"
                                suffix={<EditOutlined className="ui-test-case-step-title-edit-icon text-xs text-[var(--tp-text-muted)]" />}
                              />}
                            </Form.Item>
                          </div>
                        </div>
                      </div>
                      <div className="ui-test-case-step-actions flex flex-none flex-wrap items-center gap-2 pt-1.5">
                        {compact ? null : <Tooltip title="删除步骤">
                          <ProjectActionButton action="write"
                            type="text"
                            size="small"
                            className="ui-test-case-step-delete-action action-btn-delete"
                            operation="delete" iconOnly
                            onClick={() => removeStep(remove, index)}
                          />
                        </Tooltip>}
                      </div>
                    </div>

                    {compact ? null : detailActions}
                    {compact ? null : <div className="ui-step-config-tabs mb-4 flex gap-6 border-b border-[var(--srf-card-border)]" role="tablist" aria-label="步骤配置分类">
                      <button type="button" role="tab" aria-selected={activeTab === 'basic'} className={`cursor-pointer border-0 border-b-2 border-transparent bg-transparent px-0 py-2 text-[var(--srf-text-secondary)]${activeTab === 'basic' ? ' border-b-[var(--srf-accent)] font-semibold text-[var(--srf-accent)]' : ''}`} onClick={() => onTabChange?.('basic')}>基础配置</button>
                      <button type="button" role="tab" aria-selected={activeTab === 'extract'} className={`cursor-pointer border-0 border-b-2 border-transparent bg-transparent px-0 py-2 text-[var(--srf-text-secondary)]${activeTab === 'extract' ? ' border-b-[var(--srf-accent)] font-semibold text-[var(--srf-accent)]' : ''}`} onClick={() => onTabChange?.('extract')}>后置提取</button>
                    </div>}
                    <div className="ui-test-case-step-body flex flex-col gap-2 border-0 bg-transparent p-0">
                      <div className="ui-test-case-step-grid ui-test-case-step-core-grid grid grid-cols-1 items-start gap-4" hidden={activeTab !== 'basic'}>
                        <Form.Item
                          {...fieldProps}
                          noStyle={compact}
                          name={[field.name, 'keyword']}
                          label="关键字"
                          rules={[
                            { required: true, message: '请选择步骤关键字' },
                            {
                              validator(_, value: string | undefined) {
                                if (!value || isValidUiStepKeyword(value)) return Promise.resolve()
                                return Promise.reject(new Error('当前关键字不受支持，请重新选择'))
                              },
                            },
                          ]}
                        >
                          {compact ? null : <Select
                            showSearch
                            placeholder="请选择关键字"
                            options={uiTestKeywordOptions}
                            optionFilterProp="label"
                          />}
                        </Form.Item>
                        <Form.Item
                          {...fieldProps}
                          noStyle={compact}
                          name={[field.name, 'locatorType']}
                          label="定位方式"
                          hidden={!compact && !showLocatorTypeField}
                          dependencies={[['steps', field.name, 'keyword']]}
                          rules={[
                            ({ getFieldValue }) => ({
                              validator(_, value: string | undefined) {
                                const keyword = getFieldValue(['steps', field.name, 'keyword'])
                                if (!requiresUiStepLocator(keyword)) {
                                  return Promise.resolve()
                                }
                                if (!value?.trim()) {
                                  return Promise.reject(new Error('当前关键字需要选择定位方式'))
                                }
                                if (!isValidUiStepLocatorType(value)) {
                                  return Promise.reject(new Error('当前定位方式不受支持，请重新选择'))
                                }
                                return Promise.resolve()
                              },
                            }),
                          ]}
                        >
                          {compact ? null : <Select
                            showSearch
                            placeholder={stepRequiresLocator ? '请选择定位方式' : '按需选择定位方式'}
                            options={uiTestLocatorTypeOptions}
                            optionFilterProp="label"
                            allowClear={!stepRequiresLocator}
                          />}
                        </Form.Item>
                      </div>

                      <div className="ui-test-case-step-detail-grid grid grid-cols-1 items-start gap-4" hidden={activeTab !== 'basic'}>
                        <Form.Item
                          {...fieldProps}
                          noStyle={compact}
                          name={[field.name, 'locatorValue']}
                          label="定位值"
                          hidden={!compact && !showLocatorFields}
                          className={`ui-test-case-step-field ${locatorValueFieldClass} col-span-1`}
                          dependencies={[['steps', field.name, 'keyword']]}
                          rules={[
                            ({ getFieldValue }) => ({
                              validator(_, value: string | undefined) {
                                const keyword = getFieldValue(['steps', field.name, 'keyword'])
                                if (!requiresUiStepLocator(keyword) || value?.trim()) {
                                  return Promise.resolve()
                                }
                                return Promise.reject(new Error('当前关键字需要填写定位值'))
                              },
                            }),
                          ]}
                        >
                          {compact ? null : <Input
                            ref={bindTemplateInputRef(field.name, 'locatorValue')}
                            suffix={renderTemplatePickerLabel(field.name, 'locatorValue', '')}
                            placeholder={stepRequiresLocator ? '例如：#username' : '按需填写'}
                            maxLength={400}
                          />}
                        </Form.Item>

                        {step?.keyword === 'upload_file' ? <UiStepTestDataItem index={field.name} compact={compact} projectId={projectId} disabled={!can('write')} /> : null}
                        <Form.Item
                          {...fieldProps}
                          noStyle={compact}
                          name={[field.name, 'operationValue']}
                          label={<span title={operationFieldLabel}>{step?.keyword === 'open' ? '页面 URL' : '操作值'}</span>}
                          hidden={!compact && !showOperationField}
                          className={`ui-test-case-step-field ${operationValueFieldClass} col-span-1`}
                          dependencies={[['steps', field.name, 'keyword']]}
                          rules={[
                            {
                              warningOnly: true,
                              validator(_, value: string | undefined) {
                                if (value && /\{\{\s*baseUrl\s*\}\}(?![/?#]|$)/.test(value.trim())) {
                                  return Promise.reject(new Error('{{baseUrl}} 后面建议加 /，避免和域名拼在一起'))
                                }
                                return Promise.resolve()
                              },
                            },
                            ({ getFieldValue }) => ({
                              validator(_, value: string | undefined) {
                                const keyword = getFieldValue(['steps', field.name, 'keyword'])
                                const trimmedValue = value?.trim()

                                if (keyword === 'open') {
                                  if (!trimmedValue) {
                                    return Promise.reject(new Error('open 步骤请填写完整 URL 或 {{baseUrl}} 模板'))
                                  }
                                  if (isValidUiOpenUrl(trimmedValue)) {
                                    return Promise.resolve()
                                  }
                                  return Promise.reject(new Error('open 步骤请填写完整 URL 或 {{baseUrl}} 模板'))
                                }

                                const requiredValueLabels: Record<string, string> = {
                                  input: '输入值',
                                  press: '按键或组合键',
                                  wait_text: '等待文本',
                                  assert_text: '期望文本',
                                  assert_url: '期望 URL',
                                }
                                if (keyword && requiredValueLabels[keyword] && !trimmedValue) {
                                  return Promise.reject(new Error(`${keyword} 步骤请填写${requiredValueLabels[keyword]}`))
                                }

                                if (keyword === 'sleep' || keyword === 'assert_visible' || keyword === 'assert_hidden') {
                                  if (!trimmedValue) {
                                    return Promise.reject(new Error(`${keyword} 步骤请填写毫秒数`))
                                  }
                                  if (isValidUiIntegerOrVariable(trimmedValue)) {
                                    return Promise.resolve()
                                  }
                                  return Promise.reject(new Error(`${keyword} 步骤请填写非负整数毫秒数或变量模板`))
                                }

                                if (!trimmedValue) {
                                  return Promise.resolve()
                                }

                                return Promise.resolve()
                              },
                            }),
                          ]}
                        >
                          {compact ? null : <Input
                            ref={bindTemplateInputRef(field.name, 'operationValue')}
                            suffix={renderTemplatePickerLabel(field.name, 'operationValue', '')}
                            placeholder={operationFieldPlaceholder}
                            maxLength={400}
                          />}
                        </Form.Item>

                        <Form.Item
                          {...fieldProps}
                          noStyle={compact}
                          name={[field.name, 'comparator']}
                          label="比较器"
                          hidden={!compact && !stepUsesComparator}
                          className="ui-test-case-step-field ui-test-case-step-field-third col-span-1"
                          dependencies={[['steps', field.name, 'keyword']]}
                          rules={[
                            ({ getFieldValue }) => ({
                              validator(_, value: string | undefined) {
                                const keyword = getFieldValue(['steps', field.name, 'keyword'])
                                if (!usesUiStepComparator(keyword)) {
                                  return Promise.resolve()
                                }
                                if (!value?.trim()) {
                                  return Promise.reject(new Error('当前断言步骤需要选择比较器'))
                                }
                                if (!isValidUiStepComparator(value)) {
                                  return Promise.reject(new Error('当前比较器不受支持，请重新选择'))
                                }
                                return Promise.resolve()
                              },
                            }),
                          ]}
                        >
                          {compact ? null : <Select placeholder="请选择比较器" options={uiTestComparatorOptions} />}
                        </Form.Item>
                      </div>

                      <div className="ui-test-case-step-extract flex flex-col gap-2 border-t border-dashed border-[var(--tp-border)] pt-3" hidden={activeTab !== 'extract'}>
                        <div className="ui-test-case-step-extract-head flex items-baseline gap-2.5">
                          <span className="ui-test-case-step-extract-title text-xs font-semibold">后置提取</span>
                        </div>
                        <Form.List name={[field.name, 'saveTo']}>
                          {(saveFields, { add: addSaveRule, remove: removeSaveRule }) => (
                            <>
                              {saveFields.length === 0 && !compact ? (
                                <div className="ui-test-case-step-extract-empty text-xs leading-[18px] text-[var(--tp-text-secondary)]">当前没有提取规则</div>
                              ) : null}
                              {saveFields.map((saveField) => {
                                const { key: saveKey, ...saveFieldProps } = saveField
                                const ruleName = step?.saveTo?.[saveField.name]?.name?.trim() ?? ''
                                const ownerStepIndex = ruleName ? saveNameOwners.get(ruleName) : undefined
                                return (
                                  <div key={saveKey} className="ui-test-case-step-extract-row grid grid-cols-2 items-start gap-2 max-[1180px]:grid-cols-2">
                                    <Form.Item
                                      {...saveFieldProps}
                                      noStyle={compact}
                                      name={[saveField.name, 'name']}
                                      className="ui-test-case-step-extract-name"
                                      extra={
                                        ownerStepIndex !== undefined && ownerStepIndex < index ? (
                                          <span className="ui-test-case-step-extract-warning text-[11px] leading-4 text-[var(--app-status-warning-text)]">
                                            同名变量会覆盖第 {ownerStepIndex + 1} 步写入的值
                                          </span>
                                        ) : undefined
                                      }
                                      rules={[
                                        { required: true, whitespace: true, message: '请输入变量名' },
                                        {
                                          validator(_, value: string | undefined) {
                                            const name = value?.trim() ?? ''
                                            if (!name) return Promise.resolve()
                                            if (/[{}|]/.test(name) || /\s/.test(name)) {
                                              return Promise.reject(new Error('变量名不能包含空白、{ } 或 |'))
                                            }
                                            if (name === 'baseUrl') {
                                              return Promise.reject(new Error('baseUrl 是内置变量名'))
                                            }
                                            if (name.startsWith('$') || name.startsWith('data.')) {
                                              return Promise.reject(new Error('变量名不能以 $ 或 data. 开头'))
                                            }
                                            return Promise.resolve()
                                          },
                                        },
                                      ]}
                                    >
                                      {compact ? null : <Input placeholder="变量名" maxLength={120} />}
                                    </Form.Item>
                                    <Form.Item
                                      {...saveFieldProps}
                                      noStyle={compact}
                                      name={[saveField.name, 'source']}
                                      className="ui-test-case-step-extract-source"
                                      initialValue="text"
                                    >
                                      {compact ? null : <Select options={uiStepSaveSourceOptions} />}
                                    </Form.Item>
                                    <Form.Item
                                      {...saveFieldProps}
                                      noStyle={compact}
                                      name={[saveField.name, 'locatorType']}
                                      className="ui-test-case-step-extract-locator-type"
                                      dependencies={[['steps', field.name, 'saveTo', saveField.name, 'locatorValue']]}
                                    >
                                      {compact ? null : <Select
                                        allowClear
                                        placeholder="定位方式"
                                        options={uiTestLocatorTypeOptions}
                                        optionFilterProp="label"
                                        showSearch
                                      />}
                                    </Form.Item>
                                    <Form.Item
                                      {...saveFieldProps}
                                      noStyle={compact}
                                      name={[saveField.name, 'locatorValue']}
                                      className="ui-test-case-step-extract-locator-value"
                                      dependencies={[['steps', field.name, 'saveTo', saveField.name, 'locatorType']]}
                                      rules={[
                                        ({ getFieldValue }) => ({
                                          validator(_, value: string | undefined) {
                                            const path = ['steps', field.name, 'saveTo', saveField.name] as const
                                            const locatorType = getFieldValue([...path, 'locatorType']) as string | undefined
                                            const source = getFieldValue([...path, 'source']) as string | undefined
                                            const locatorValue = value?.trim() ?? ''
                                            if (source === 'url') return Promise.resolve()
                                            if (/\{\{/.test(locatorValue)) {
                                              return Promise.reject(new Error('提取定位不支持变量'))
                                            }
                                            if (Boolean(locatorType?.trim()) !== Boolean(locatorValue)) {
                                              return Promise.reject(new Error('定位方式与定位值需要同时填写或同时留空'))
                                            }
                                            const stepLocatorType = getFieldValue(['steps', field.name, 'locatorType']) as string | undefined
                                            const stepLocatorValue = getFieldValue(['steps', field.name, 'locatorValue']) as string | undefined
                                            if (!locatorType?.trim() && !locatorValue && !(stepLocatorType?.trim() && stepLocatorValue?.trim())) {
                                              return Promise.reject(new Error('本步骤没有可继承的定位，请填写定位方式与定位值'))
                                            }
                                            return Promise.resolve()
                                          },
                                        }),
                                      ]}
                                    >
                                      {compact ? null : <Input placeholder="定位值，留空继承步骤定位" maxLength={400} />}
                                    </Form.Item>
                                    <Form.Item
                                      {...saveFieldProps}
                                      noStyle={compact}
                                      name={[saveField.name, 'attribute']}
                                      className="ui-test-case-step-extract-attribute"
                                      dependencies={[['steps', field.name, 'saveTo', saveField.name, 'source']]}
                                      rules={[
                                        ({ getFieldValue }) => ({
                                          validator(_, value: string | undefined) {
                                            const source = getFieldValue([
                                              'steps',
                                              field.name,
                                              'saveTo',
                                              saveField.name,
                                              'source',
                                            ]) as string | undefined
                                            if (source === 'attribute' && !value?.trim()) {
                                              return Promise.reject(new Error('属性来源必须填写属性名'))
                                            }
                                            return Promise.resolve()
                                          },
                                        }),
                                      ]}
                                    >
                                      {compact ? null : <Input placeholder="属性名（属性来源必填）" maxLength={120} />}
                                    </Form.Item>
                                    <Form.Item
                                      {...saveFieldProps}
                                      noStyle={compact}
                                      name={[saveField.name, 'defaultValue']}
                                      className="ui-test-case-step-extract-default"
                                    >
                                      {compact ? null : <Input placeholder="默认值（可选）" maxLength={400} />}
                                    </Form.Item>
                                    {compact ? null : <Tooltip title="删除提取规则">
                                      <ProjectActionButton
                                        action="write"
                                        type="text"
                                        size="small"
                                        operation="delete"
                                        iconOnly
                                        className="ui-test-case-step-extract-remove action-btn-delete"
                                        onClick={() => removeSaveRule(saveField.name)}
                                      />
                                    </Tooltip>}
                                  </div>
                                )
                              })}
                              {compact ? null : <ProjectActionButton
                                action="write"
                                type="dashed"
                                size="small"
                                operation="create"
                                onClick={() => addSaveRule({ name: '', source: 'text' })}
                              >
                                添加提取
                              </ProjectActionButton>}
                            </>
                          )}
                        </Form.List>
                      </div>
                    </div>
                  </div>
                )
              })}
            </div>
          )}
        </>
      )}
    </Form.List>
  )
}
