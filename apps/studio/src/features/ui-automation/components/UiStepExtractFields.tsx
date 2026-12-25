import { ProjectActionButton } from '@/domain/projects/components/ProjectActionButton'
import type { ProjectAction } from '@/domain/projects/types'
import { Form, Input, Select, Tooltip, type FormListFieldData } from 'antd'
import { uiStepSaveSourceOptions, uiTestLocatorTypeOptions } from '../config/stepConfig'
import { validateSaveAttribute, validateSaveLocatorValue, validateSaveVarName } from '../utils/stepValidators'
import type { UiTestStepFormValue } from '../utils/uiTestCaseEditor'

type RowProps = {
  stepName: number
  stepIndex: number
  step?: UiTestStepFormValue
  saveField: FormListFieldData
  compact: boolean
  saveNameOwners: Map<string, number>
  onRemove: (name: number) => void
}

function ExtractRuleRow({ stepName, stepIndex, step, saveField, compact, saveNameOwners, onRemove }: RowProps) {
  const { key: _saveKey, ...saveFieldProps } = saveField
  const ruleName = step?.saveTo?.[saveField.name]?.name?.trim() ?? ''
  const ownerStepIndex = ruleName ? saveNameOwners.get(ruleName) : undefined

  return (
    <div className="grid grid-cols-[minmax(0,1fr)_120px_130px_minmax(0,1.2fr)_minmax(0,1fr)_minmax(0,1fr)_auto] items-start gap-2 max-[1280px]:grid-cols-2">
      <Form.Item
        {...saveFieldProps}
        noStyle={compact}
        name={[saveField.name, 'name']}
        className="mb-0"
        extra={
          ownerStepIndex !== undefined && ownerStepIndex < stepIndex ? (
            <span className="text-[11px] leading-4 text-[var(--app-status-warning-text)]">
              同名变量会覆盖第 {ownerStepIndex + 1} 步写入的值
            </span>
          ) : undefined
        }
        rules={[{ required: true, whitespace: true, message: '请输入变量名' }, { validator: validateSaveVarName }]}
      >
        {compact ? null : <Input placeholder="变量名" maxLength={120} />}
      </Form.Item>
      <Form.Item {...saveFieldProps} noStyle={compact} name={[saveField.name, 'source']} className="mb-0" initialValue="text">
        {compact ? null : <Select options={uiStepSaveSourceOptions} />}
      </Form.Item>
      <Form.Item
        {...saveFieldProps}
        noStyle={compact}
        name={[saveField.name, 'locatorType']}
        className="mb-0"
        dependencies={[['steps', stepName, 'saveTo', saveField.name, 'locatorValue']]}
      >
        {compact ? null : (
          <Select allowClear placeholder="定位方式" options={uiTestLocatorTypeOptions} optionFilterProp="label" showSearch />
        )}
      </Form.Item>
      <Form.Item
        {...saveFieldProps}
        noStyle={compact}
        name={[saveField.name, 'locatorValue']}
        className="mb-0"
        dependencies={[['steps', stepName, 'saveTo', saveField.name, 'locatorType']]}
        rules={[({ getFieldValue }) => ({ validator: validateSaveLocatorValue(getFieldValue, stepName, saveField.name) })]}
      >
        {compact ? null : <Input placeholder="定位值，留空继承步骤定位" maxLength={400} />}
      </Form.Item>
      <Form.Item
        {...saveFieldProps}
        noStyle={compact}
        name={[saveField.name, 'attribute']}
        className="mb-0"
        dependencies={[['steps', stepName, 'saveTo', saveField.name, 'source']]}
        rules={[({ getFieldValue }) => ({ validator: validateSaveAttribute(getFieldValue, stepName, saveField.name) })]}
      >
        {compact ? null : <Input placeholder="属性名（属性来源必填）" maxLength={120} />}
      </Form.Item>
      <Form.Item {...saveFieldProps} noStyle={compact} name={[saveField.name, 'defaultValue']} className="mb-0">
        {compact ? null : <Input placeholder="默认值（可选）" maxLength={400} />}
      </Form.Item>
      {compact ? null : (
        <Tooltip title="删除提取规则">
          <ProjectActionButton
            action="write"
            type="text"
            size="small"
            operation="delete"
            iconOnly
            className="action-btn-delete"
            onClick={() => onRemove(saveField.name)}
          />
        </Tooltip>
      )}
    </div>
  )
}

type Props = {
  stepName: number
  stepIndex: number
  step?: UiTestStepFormValue
  compact: boolean
  hidden: boolean
  saveNameOwners: Map<string, number>
  can: (action: ProjectAction) => boolean
}

export function UiStepExtractFields({ stepName, stepIndex, step, compact, hidden, saveNameOwners }: Props) {
  return (
    <div className="flex flex-col gap-2.5" hidden={hidden}>
      <Form.List name={[stepName, 'saveTo']}>
        {(saveFields, { add: addSaveRule, remove: removeSaveRule }) => (
          <>
            {saveFields.length === 0 && !compact ? (
              <div className="text-xs leading-[18px] text-[var(--srf-text-secondary)]">当前没有提取规则</div>
            ) : null}
            {saveFields.map((saveField) => (
              <ExtractRuleRow
                key={saveField.key}
                stepName={stepName}
                stepIndex={stepIndex}
                step={step}
                saveField={saveField}
                compact={compact}
                saveNameOwners={saveNameOwners}
                onRemove={removeSaveRule}
              />
            ))}
            {compact ? null : (
              <div>
                <ProjectActionButton
                  action="write"
                  type="dashed"
                  size="small"
                  operation="create"
                  onClick={() => addSaveRule({ name: '', source: 'text' })}
                >
                  添加提取
                </ProjectActionButton>
              </div>
            )}
          </>
        )}
      </Form.List>
    </div>
  )
}
