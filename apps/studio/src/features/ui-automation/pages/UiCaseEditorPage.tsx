import { PlusOutlined } from '@ant-design/icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, Button, Form, Input, Spin } from 'antd'
import { useState } from 'react'
import { useParams } from 'react-router-dom'
import { refreshCoverage } from '@/domain/cases/utils/refreshCoverage'
import { DynamicValuePickerModal } from '@/domain/projects/components/DynamicValuePickerModal'
import { ProjectAccessScope } from '@/domain/projects/components/ProjectAccessScope'
import { useProjectAccess } from '@/domain/projects/hooks/useProjectAccess'
import { api } from '@/services/api'
import { CaseInvalidatedTag } from '@/shared/components/CaseInvalidatedTag'
import { uiBuiltinTemplateFunctions } from '@/shared/constants/templateFunctions'
import '@/shared/styles/surface-tokens.css'
import { message } from '@/shared/utils/feedback'
import { libraryCardShellClass } from '@/shared/utils/libraryClasses'
import { getErrorMessage } from '@/utils/format'
import { UiBreadcrumb } from '../components/UiBreadcrumb'
import { UiCaseSidebar } from '../components/UiCaseSidebar'
import { UiStepEditor } from '../components/UiStepEditor'
import { useUiCaseDraft } from '../hooks/useUiCaseDraft'
import { useUiCaseOptions } from '../hooks/useUiCaseOptions'
import { useUiCaseSteps } from '../hooks/useUiCaseSteps'
import shellStyles from '../styles/ui-detail-shell.module.css'
import suiteStyles from '../styles/ui-suite.module.css'
import type { UiTestCase } from '../types'
import { UI_TEMPLATE_FIELD_LABELS } from '../utils/detailView'
import type { UiStepCategoryFilter } from '../utils/stepCategory'
import { uiDetailHeaderClass } from '../utils/uiDetailClasses'
import { parseStepsJson, serializeSteps, type UiTestCaseFormValues } from '../utils/uiTestCaseEditor'

const CATEGORY_FILTERS: Array<{ value: UiStepCategoryFilter; label: string }> = [
  { value: 'all', label: '全部' },
  { value: 'nav', label: '导航' },
  { value: 'action', label: '操作' },
  { value: 'assert', label: '断言' },
]

export function UiCaseEditorPage() {
  const { caseId = '' } = useParams()
  const query = useQuery({ queryKey: ['uiCase', caseId], queryFn: () => api.getUiCase(caseId) })
  if (query.error) return <Alert type="error" title={getErrorMessage(query.error)} />
  if (!query.data) return <Spin />
  return <ProjectAccessScope projectId={query.data.projectId}><Editor key={caseId} item={query.data} /></ProjectAccessScope>
}

function Editor({ item }: { item: UiTestCase }) {
  const [filterCategory, setFilterCategory] = useState<UiStepCategoryFilter>('all')
  const [searchQuery, setSearchQuery] = useState('')
  const queryClient = useQueryClient()
  const { can } = useProjectAccess(item.projectId)
  const options = useUiCaseOptions(item.projectId)
  const draft = useUiCaseDraft()
  const { caseForm, watchedSteps, templatePickerTarget: target } = draft
  const writable = can('write')
  const steps = useUiCaseSteps(draft, writable)
  const save = useMutation({
    mutationFn: (values: UiTestCaseFormValues) => api.updateUiCase(item.caseId, {
      name: values.name.trim(),
      module: values.module?.trim() ?? '',
      softwareRepositoryId: values.softwareRepositoryId ?? null,
      requirementId: values.requirementId ?? null,
      ...(JSON.stringify(values.steps) !== JSON.stringify(parseStepsJson(item.stepsJson)) && { stepsJson: serializeSteps(values.steps) }),
    }),
    onSuccess: (result) => {
      queryClient.setQueryData(['uiCase', item.caseId], result)
      draft.setCaseDirty(false)
      void refreshCoverage(queryClient)
      message.success('UI 用例已保存')
    },
    onError: (error) => message.error(getErrorMessage(error)),
  })
  const repositoryId = Form.useWatch('softwareRepositoryId', caseForm)
  const watchedName = Form.useWatch('name', caseForm) ?? item.name

  return (
    <div className={`workbench-page tp-surface flex min-h-0 flex-1 flex-col overflow-auto p-3 ${suiteStyles.scope} ${shellStyles.scope}`}>
      <Form
        form={caseForm}
        layout="vertical"
        className="flex min-h-0 flex-1 flex-col gap-3"
        requiredMark={false}
        initialValues={{ ...item, steps: parseStepsJson(item.stepsJson) }}
        onValuesChange={() => draft.setCaseDirty(true)}
        onFinish={() => save.mutate(caseForm.getFieldsValue(true))}
        onFinishFailed={({ errorFields }) => {
          const path = errorFields.find((field) => field.name[0] === 'steps')?.name
          if (path && typeof path[1] === 'number') {
            setFilterCategory('all')
            setSearchQuery('')
            steps.expandStep(path[1], path.includes('saveTo') ? 'extract' : 'basic')
          }
        }}
      >
        <header className={uiDetailHeaderClass}>
          <div className="ui-wb-toolbar tp-list-toolbar flex flex-wrap items-center gap-2">
            <UiBreadcrumb name={watchedName} />
            <CaseInvalidatedTag invalidatedAt={item.invalidatedAt} />
            <span className="mr-auto text-xs text-[var(--srf-text-secondary)]">{draft.caseDirty && '未保存'}</span>
            <Button
              aria-label="保存"
              type="primary"
              disabled={!writable}
              loading={save.isPending}
              onClick={() => caseForm.submit()}
            >
              保存
            </Button>
          </div>
        </header>
        {options.error && <Alert type="error" title={getErrorMessage(options.error)} />}

        <div className="grid min-h-[600px] flex-1 grid-cols-[minmax(0,1fr)_356px] gap-3 max-[1100px]:grid-cols-1">
          <section className={`${libraryCardShellClass} min-w-0`}>
            <div className="flex flex-none flex-wrap items-center gap-2.5 border-b border-[var(--srf-card-border)] px-4 py-2.5">
              <strong className="text-[13.5px] text-[var(--srf-text)]">执行步骤（{watchedSteps.length}）</strong>
              <div className="inline-flex rounded-md border border-[var(--srf-card-border)] bg-[var(--srf-card-meta-bg)] p-0.5">
                {CATEGORY_FILTERS.map((option) => (
                  <button
                    key={option.value}
                    type="button"
                    className={`cursor-pointer rounded border-0 px-2.5 py-0.5 text-xs ${
                      filterCategory === option.value
                        ? 'bg-[var(--srf-hover)] font-semibold text-[var(--srf-text)]'
                        : 'bg-transparent text-[var(--srf-text-muted)] hover:text-[var(--srf-text)]'
                    }`}
                    onClick={() => setFilterCategory(option.value)}
                  >
                    {option.label}
                  </button>
                ))}
              </div>
              <Input
                allowClear
                size="small"
                value={searchQuery}
                placeholder="搜索步骤名、定位器或值..."
                className="ml-auto w-[220px] max-[1280px]:w-[160px]"
                onChange={(event) => setSearchQuery(event.target.value)}
              />
              <Button size="small" onClick={steps.collapseAll} disabled={steps.expandedIndices.size === 0}>
                全部收起
              </Button>
              <Button size="small" icon={<PlusOutlined />} disabled={!writable || save.isPending} onClick={steps.addStep}>
                添加步骤
              </Button>
            </div>
            <div className="min-h-0 flex-1 overflow-y-auto">
              <UiStepEditor
                projectId={item.projectId}
                repositoryId={repositoryId}
                watchedSteps={watchedSteps}
                expandedIndices={steps.expandedIndices}
                onToggleExpand={steps.toggleExpand}
                stepTabs={steps.stepTabs}
                onTabChange={steps.setStepTab}
                filterCategory={filterCategory}
                searchQuery={searchQuery}
                can={can}
                onInsertAfter={steps.insertStepAfter}
                onDuplicate={steps.duplicateStep}
                onReorder={steps.reorderStep}
                onSelectElement={steps.selectElementForStep}
                removeStep={steps.removeStep}
                renderTemplatePickerLabel={steps.renderTemplatePickerLabel}
                bindTemplateInputRef={steps.bindTemplateInputRef}
              />
            </div>
          </section>

          <UiCaseSidebar
            item={item}
            steps={watchedSteps}
            options={options}
            canWrite={writable}
            disabled={!writable || save.isPending}
          />
        </div>
      </Form>

      <DynamicValuePickerModal
        open={Boolean(target)}
        environmentVars={[]}
        hasEnvironment={false}
        builtinFunctions={uiBuiltinTemplateFunctions}
        formatVariableToken={steps.formatEnvironmentTokenForTarget}
        targetLabel={target ? UI_TEMPLATE_FIELD_LABELS[target.fieldKey] : undefined}
        onInsert={(token) => { if (target) steps.insertTemplateToken(target.stepIndex, target.fieldKey, token) }}
        onClose={() => draft.setTemplatePickerTarget(null)}
      />
    </div>
  )
}
