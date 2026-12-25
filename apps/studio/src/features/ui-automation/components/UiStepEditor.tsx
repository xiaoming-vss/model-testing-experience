import { CopyOutlined, DownOutlined, HolderOutlined, PlusOutlined } from '@ant-design/icons'
import { Button, Empty, Form, Switch, Tooltip, type FormListFieldData, type InputRef } from 'antd'
import { useState, type JSX } from 'react'
import { ProjectActionButton } from '@/domain/projects/components/ProjectActionButton'
import type { ProjectAction } from '@/domain/projects/types'
import type { UiStepTab } from '@/features/ui-automation/hooks/useUiCaseSteps'
import { type UiTemplateFieldKey } from '@/features/ui-automation/utils/detailView'
import {
  getUiStepKeywordToneClass,
  matchesUiStepFilter,
  type UiStepCategoryFilter,
} from '@/features/ui-automation/utils/stepCategory'
import type { UiTestStepFormValue } from '@/features/ui-automation/utils/uiTestCaseEditor'
import workbenchStyles from '../styles/ui-suite-workbench.module.css'
import { UiStepBasicFields } from './UiStepBasicFields'
import { UiStepExtractFields } from './UiStepExtractFields'

type Props = {
  projectId: string
  repositoryId?: string | null
  watchedSteps: UiTestStepFormValue[]
  expandedIndices: Set<number>
  onToggleExpand: (index: number) => void
  stepTabs: Record<number, UiStepTab>
  onTabChange: (index: number, tab: UiStepTab) => void
  filterCategory?: UiStepCategoryFilter
  searchQuery?: string
  can: (action: ProjectAction) => boolean
  onInsertAfter?: (index: number) => void
  onDuplicate?: (index: number) => void
  onReorder?: (fromIndex: number, toIndex: number) => void
  onSelectElement?: (index: number, locatorType: string, locatorValue: string) => void
  removeStep: (remove: (index: number | number[]) => void, index: number) => void
  renderTemplatePickerLabel: (stepIndex: number, fieldKey: UiTemplateFieldKey, label: string) => JSX.Element
  bindTemplateInputRef: (stepIndex: number, fieldKey: UiTemplateFieldKey) => (instance: InputRef | null) => void
}

type RowProps = Props & {
  field: FormListFieldData
  index: number
  step?: UiTestStepFormValue
  writable: boolean
  saveNameOwners: Map<string, number>
  dragIndex: number | null
  dropTarget: { index: number; position: 'before' | 'after' } | null
  setDragIndex: (index: number | null) => void
  setDropTarget: (target: { index: number; position: 'before' | 'after' } | null) => void
  remove: (index: number | number[]) => void
}

function StepAccordionRow(props: RowProps) {
  const {
    projectId, repositoryId, field, index, step, expandedIndices, onToggleExpand, stepTabs, onTabChange,
    filterCategory = 'all', searchQuery = '', can, writable, onInsertAfter, onDuplicate, onReorder,
    onSelectElement, removeStep, remove, renderTemplatePickerLabel, bindTemplateInputRef,
    saveNameOwners, dragIndex, dropTarget, setDragIndex, setDropTarget,
  } = props
  const { key: _fieldKey, ...fieldProps } = field
  const isExpanded = expandedIndices.has(index)
  const compact = !isExpanded
  const activeTab = stepTabs[index] ?? 'basic'
  const visibleByFilter = matchesUiStepFilter(step, filterCategory, searchQuery)
  const enabled = step?.enabled !== false
  const saveCount = step?.saveTo?.length ?? 0
  const firstSaveName = step?.saveTo?.[0]?.name?.trim()
  const isDropBefore = dropTarget?.index === index && dropTarget.position === 'before'
  const isDropAfter = dropTarget?.index === index && dropTarget.position === 'after'

  return (
    <article
      data-step-index={index}
      hidden={!visibleByFilter}
      draggable={writable}
      onDragStart={(event) => {
        const target = event.target as HTMLElement
        if (!writable || ['INPUT', 'TEXTAREA', 'BUTTON', 'SELECT'].includes(target.tagName)) {
          event.preventDefault()
          return
        }
        setDragIndex(index)
        event.dataTransfer.effectAllowed = 'move'
      }}
      onDragEnd={() => { setDragIndex(null); setDropTarget(null) }}
      onDragOver={(event) => {
        if (dragIndex === null || dragIndex === index) return
        event.preventDefault()
        const rect = event.currentTarget.getBoundingClientRect()
        setDropTarget({ index, position: event.clientY < rect.top + rect.height / 2 ? 'before' : 'after' })
      }}
      onDrop={(event) => {
        event.preventDefault()
        if (dragIndex === null || dragIndex === index) return
        const rect = event.currentTarget.getBoundingClientRect()
        const before = event.clientY < rect.top + rect.height / 2
        let toIndex = index
        if (dragIndex < index) toIndex -= 1
        if (!before) toIndex += 1
        onReorder?.(dragIndex, toIndex)
        setDragIndex(null)
        setDropTarget(null)
      }}
      className={`group relative overflow-hidden rounded-[var(--srf-radius-control)] border transition-[background-color,border-color,box-shadow] ${
        isExpanded
          ? 'border-[var(--srf-accent-border)] bg-[var(--srf-card)] shadow-[inset_3px_0_0_var(--srf-accent)]'
          : 'border-[var(--srf-card-border)] bg-[var(--srf-card)] hover:border-[var(--srf-accent-border)] hover:bg-[var(--srf-hover)]'
      } ${dragIndex === index ? 'opacity-40' : !enabled ? 'opacity-55' : ''} ${
        isDropBefore ? 'border-t-2 border-t-[var(--srf-accent)]' : ''
      } ${isDropAfter ? 'border-b-2 border-b-[var(--srf-accent)]' : ''}`}
    >
      <div
        role="button"
        tabIndex={0}
        aria-expanded={isExpanded}
        onClick={() => onToggleExpand(index)}
        onKeyDown={(event) => {
          if (event.key === 'Enter' || event.key === ' ') {
            event.preventDefault()
            onToggleExpand(index)
          }
        }}
        className="flex cursor-pointer select-none items-center gap-3 px-4 py-2.5"
      >
        <span
          title={writable ? '按住拖拽调整顺序' : undefined}
          onClick={(event) => event.stopPropagation()}
          className={`inline-flex h-5 w-4 shrink-0 items-center justify-center rounded text-[var(--srf-text-muted)] transition-opacity ${
            writable ? 'cursor-grab opacity-45 hover:bg-[var(--srf-hover)] hover:text-[var(--srf-text)] hover:opacity-100 active:cursor-grabbing' : 'opacity-25'
          }`}
        >
          <HolderOutlined />
        </span>
        <span className="w-7 shrink-0 font-mono text-xs text-[var(--srf-text-muted)]">#{String(index + 1).padStart(2, '0')}</span>
        <span className="w-[96px] shrink-0">
          <span className={`inline-flex h-[22px] items-center rounded px-2 font-mono text-[11px] font-medium ${getUiStepKeywordToneClass(step?.keyword)}`}>
            {step?.keyword || '待配置'}
          </span>
        </span>
        <span className={`w-[190px] shrink-0 truncate text-[13px] text-[var(--srf-text)] max-[1200px]:w-auto max-[1200px]:flex-1 ${isExpanded ? 'font-semibold' : 'font-medium'}`}>
          {step?.stepName || '未命名步骤'}
        </span>
        <div className="flex min-w-0 flex-1 items-center gap-2.5 font-mono text-xs text-[var(--srf-text-muted)] max-[1200px]:hidden">
          {step?.locatorType && step?.locatorValue ? (
            <span className="max-w-[340px] truncate" title={`${step.locatorType}=${step.locatorValue}`}>
              {`${step.locatorType}=${step.locatorValue}`}
            </span>
          ) : null}
          {step?.operationValue ? (
            <span
              title={step.operationValue}
              className="max-w-[280px] flex-none truncate rounded border border-[var(--srf-card-border)] bg-[var(--srf-hover)] px-2 py-0.5 text-[11px] text-[var(--srf-text)]"
            >
              {step.keyword?.startsWith('assert_') ? `期望: ${step.operationValue}` : step.operationValue}
            </span>
          ) : null}
          {firstSaveName ? (
            <span className="flex-none rounded bg-[var(--app-status-review-bg)] px-1.5 py-0.5 text-[11px] text-[var(--app-status-review-text)]">
              → {firstSaveName}
            </span>
          ) : null}
        </div>
        <div className="ml-auto flex shrink-0 items-center gap-1" onClick={(event) => event.stopPropagation()}>
          {writable && onInsertAfter ? (
            <Tooltip title="在下方插入步骤">
              <Button
                type="text"
                size="small"
                aria-label="在下方插入步骤"
                icon={<PlusOutlined />}
                className="opacity-0 transition-opacity group-hover:opacity-100"
                onClick={() => onInsertAfter(index)}
              />
            </Tooltip>
          ) : null}
          <Tooltip title="删除步骤">
            <ProjectActionButton
              action="write"
              type="text"
              size="small"
              operation="delete"
              iconOnly
              className="action-btn-delete opacity-0 transition-opacity group-hover:opacity-100"
              onClick={() => removeStep(remove, index)}
            />
          </Tooltip>
          <Button
            type="text"
            size="small"
            aria-label={isExpanded ? '收起步骤' : '展开步骤'}
            icon={<DownOutlined className={`text-[11px] transition-transform ${isExpanded ? 'rotate-180' : ''}`} />}
            onClick={() => onToggleExpand(index)}
          />
        </div>
      </div>

      {compact ? (
        <>
          <Form.Item {...fieldProps} name={[field.name, 'enabled']} valuePropName="checked" noStyle>{null}</Form.Item>
          <Form.Item {...fieldProps} name={[field.name, 'continueOnFailure']} valuePropName="checked" noStyle>{null}</Form.Item>
        </>
      ) : null}

      <div
        hidden={compact}
        onClick={(event) => event.stopPropagation()}
        className={`border-t border-[var(--srf-divider)] bg-[var(--srf-hover)] px-5 pb-4 pt-0 ${workbenchStyles.stepReveal}`}
      >
        {compact ? null : (
          <div className="mb-3.5 flex flex-wrap items-center justify-between gap-4 border-b border-[var(--srf-divider)]">
            <div className="ui-step-config-tabs flex items-center gap-5" role="tablist" aria-label="步骤配置分类">
              <button
                type="button"
                role="tab"
                aria-selected={activeTab === 'basic'}
                className={`cursor-pointer border-0 border-b-2 border-transparent bg-transparent px-0 py-2.5 text-xs ${
                  activeTab === 'basic'
                    ? 'border-b-[var(--srf-accent)] font-semibold text-[var(--srf-accent)]'
                    : 'text-[var(--srf-text-secondary)] hover:text-[var(--srf-text)]'
                }`}
                onClick={() => onTabChange(index, 'basic')}
              >
                基础配置
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={activeTab === 'extract'}
                className={`cursor-pointer border-0 border-b-2 border-transparent bg-transparent px-0 py-2.5 text-xs ${
                  activeTab === 'extract'
                    ? 'border-b-[var(--srf-accent)] font-semibold text-[var(--srf-accent)]'
                    : 'text-[var(--srf-text-secondary)] hover:text-[var(--srf-text)]'
                }`}
                onClick={() => onTabChange(index, 'extract')}
              >
                后置提取{saveCount > 0 ? ` (${saveCount})` : ''}
              </button>
            </div>
            <div className="flex items-center gap-4">
              <label className="flex items-center gap-1.5 whitespace-nowrap text-xs text-[var(--srf-text-secondary)]">
                <Form.Item {...fieldProps} name={[field.name, 'enabled']} valuePropName="checked" noStyle>
                  <Switch size="small" aria-label="启用步骤" disabled={!writable} />
                </Form.Item>
                启用
              </label>
              <label className="flex items-center gap-1.5 whitespace-nowrap text-xs text-[var(--srf-text-secondary)]">
                <Form.Item {...fieldProps} name={[field.name, 'continueOnFailure']} valuePropName="checked" noStyle>
                  <Switch size="small" aria-label="失败后继续" disabled={!writable} />
                </Form.Item>
                失败后继续
              </label>
            </div>
          </div>
        )}

        <UiStepBasicFields
          projectId={projectId}
          repositoryId={repositoryId}
          field={field}
          index={index}
          step={step}
          compact={compact}
          hidden={activeTab !== 'basic'}
          writable={writable}
          onSelectElement={onSelectElement}
          renderTemplatePickerLabel={renderTemplatePickerLabel}
          bindTemplateInputRef={bindTemplateInputRef}
        />

        <UiStepExtractFields
          stepName={field.name}
          stepIndex={index}
          step={step}
          compact={compact}
          hidden={activeTab !== 'extract'}
          saveNameOwners={saveNameOwners}
          can={can}
        />

        {compact ? null : (
          <div className="mt-3.5 flex items-center gap-2 border-t border-[var(--srf-divider)] pt-3">
            {writable && onInsertAfter ? (
              <Button size="small" icon={<PlusOutlined />} onClick={() => onInsertAfter(index)}>
                在下方插入步骤
              </Button>
            ) : null}
            {writable && onDuplicate ? (
              <Button size="small" icon={<CopyOutlined />} onClick={() => onDuplicate(index)}>
                复制此步骤
              </Button>
            ) : null}
            <Button type="text" size="small" className="ml-auto" onClick={() => onToggleExpand(index)}>
              收起
            </Button>
          </div>
        )}
      </div>
    </article>
  )
}

export function UiStepEditor(props: Props) {
  const { watchedSteps, can } = props
  const [dragIndex, setDragIndex] = useState<number | null>(null)
  const [dropTarget, setDropTarget] = useState<{ index: number; position: 'before' | 'after' } | null>(null)
  const writable = can('write')

  // 同一用例内允许跨步骤重名（后写覆盖），编辑器提示第一次写入的步骤号。
  const saveNameOwners = new Map<string, number>()
  watchedSteps.forEach((step, stepIndex) =>
    step?.saveTo?.forEach((rule) => {
      const name = rule.name?.trim()
      if (name && !saveNameOwners.has(name)) saveNameOwners.set(name, stepIndex)
    }),
  )

  return (
    <Form.List name="steps">
      {(fields, { remove }) =>
        fields.length === 0 ? (
          <div className="p-8">
            <Empty description="当前还没有步骤，请点击右上角「添加步骤」开始编写" />
          </div>
        ) : (
          <div className="grid gap-2 px-5 py-3">
            {fields.map((field, index) => (
              <StepAccordionRow
                key={field.key}
                {...props}
                field={field}
                index={index}
                step={watchedSteps[index]}
                writable={writable}
                saveNameOwners={saveNameOwners}
                dragIndex={dragIndex}
                dropTarget={dropTarget}
                setDragIndex={setDragIndex}
                setDropTarget={setDropTarget}
                remove={remove}
              />
            ))}
          </div>
        )
      }
    </Form.List>
  )
}
