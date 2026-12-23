import { useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, Button, Form, Spin } from 'antd'
import { ProjectAccessScope } from '@/domain/projects/components/ProjectAccessScope'
import { useProjectAccess } from '@/domain/projects/hooks/useProjectAccess'
import { DynamicValuePickerModal } from '@/domain/projects/components/DynamicValuePickerModal'
import { refreshCoverage } from '@/domain/cases/utils/refreshCoverage'
import { uiBuiltinTemplateFunctions } from '@/shared/constants/templateFunctions'
import { CaseInvalidatedTag } from '@/shared/components/CaseInvalidatedTag'
import { libraryCardShellClass, libraryMetaTextClass } from '@/shared/utils/libraryClasses'
import { message } from '@/shared/utils/feedback'
import { api } from '@/services/api'
import { getErrorMessage } from '@/utils/format'
import { UiExecutionFlow, type UiExecutionFlowHandle } from '../components/UiExecutionFlow'
import { UiStepConfigPanel } from '../components/UiStepConfigPanel'
import { UiCaseBindings } from '../components/UiCaseBindings'
import { UiCaseMetadata } from '../components/UiCaseMetadata'
import { UiBreadcrumb } from '../components/UiBreadcrumb'
import { useUiCaseOptions } from '../hooks/useUiCaseOptions'
import { useUiCaseDraft } from '../hooks/useUiCaseDraft'
import { useUiCaseSteps } from '../hooks/useUiCaseSteps'
import { UI_TEMPLATE_FIELD_LABELS } from '../utils/detailView'
import { uiDetailHeaderClass } from '../utils/uiDetailClasses'
import { parseStepsJson, serializeSteps, type UiTestCaseFormValues } from '../utils/uiTestCaseEditor'
import type { UiTestCase } from '../types'
import '@/shared/styles/surface-tokens.css'
import suiteStyles from '../styles/ui-suite.module.css'
import shellStyles from '../styles/ui-detail-shell.module.css'

export function UiCaseEditorPage() {
  const { caseId = '' } = useParams()
  const query = useQuery({ queryKey: ['uiCase', caseId], queryFn: () => api.getUiCase(caseId) })
  if (query.error) return <Alert type="error" title={getErrorMessage(query.error)} />
  if (!query.data) return <Spin />
  return <ProjectAccessScope projectId={query.data.projectId}><Editor key={caseId} item={query.data} /></ProjectAccessScope>
}

function CoverageAndRefsPanel({ item, canWrite }: { item: UiTestCase; canWrite: boolean }) {
  return (
    <div className="grid min-h-0 flex-1 content-start gap-5 overflow-auto p-5">
      <UiCaseBindings item={item} canWrite={canWrite} />
      <section className="grid min-w-0 gap-2 border-t border-[var(--srf-divider)] pt-4">
        <strong>引用测试集（{item.suiteRefs.length}）</strong>
        {item.suiteRefs.length === 0 ? (
          <span className={libraryMetaTextClass}>暂未被任何 UI 测试集引用</span>
        ) : (
          item.suiteRefs.map(ref => (
            <Link key={ref.itemId} to={`/ui-automation/suites/${ref.suiteId}`}>
              {ref.suiteName} · #{ref.orderNo} {ref.enabled ? '' : '（已停用）'}
            </Link>
          ))
        )}
      </section>
    </div>
  )
}

function Editor({ item }: { item: UiTestCase }) {
  const [rightTab, setRightTab] = useState<'steps' | 'coverage'>('steps')
  const queryClient = useQueryClient()
  const { can } = useProjectAccess(item.projectId)
  const options = useUiCaseOptions(item.projectId)
  const draft = useUiCaseDraft()
  const { caseForm, watchedSteps, selectedStepIndex, setSelectedStepIndex, templatePickerTarget: target } = draft
  const flow = useRef<UiExecutionFlowHandle>(null)
  const writable = can('write')
  const steps = useUiCaseSteps(draft, writable)
  const needsReview = item.functionLinks.some(link => link.needsReview)
  const save = useMutation({
    mutationFn: (values: UiTestCaseFormValues) => api.updateUiCase(item.caseId, {
      name: values.name.trim(),
      module: values.module?.trim() ?? '',
      softwareRepositoryId: values.softwareRepositoryId ?? null,
      requirementId: values.requirementId ?? null,
      ...(JSON.stringify(values.steps) !== JSON.stringify(parseStepsJson(item.stepsJson)) && { stepsJson: serializeSteps(values.steps) }),
    }),
    onSuccess: result => {
      queryClient.setQueryData(['uiCase', item.caseId], result)
      draft.setCaseDirty(false)
      void refreshCoverage(queryClient)
      message.success('UI 用例已保存')
    },
    onError: error => message.error(getErrorMessage(error)),
  })
  const flowItems = watchedSteps.map((step, index) => ({
    id: String(index),
    title: step?.stepName || '未命名步骤',
    serial: `#${index + 1}`,
    caption: [step?.keyword, step?.locatorType].filter(Boolean).join(' · ') || '待配置',
    enabled: step?.enabled !== false,
  }))
  const repositoryId = Form.useWatch('softwareRepositoryId', caseForm)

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
          const path = errorFields.find(field => field.name[0] === 'steps')?.name
          if (path && typeof path[1] === 'number') {
            setRightTab('steps')
            steps.setStepConfigTab(path.includes('saveTo') ? 'extract' : 'basic')
            setSelectedStepIndex(path[1])
          }
        }}
      >
        <header className={uiDetailHeaderClass}>
          <div className="ui-wb-toolbar tp-list-toolbar flex flex-wrap items-center gap-2">
            <UiBreadcrumb name={item.name} />
            <CaseInvalidatedTag invalidatedAt={item.invalidatedAt} />
            <span className="mr-auto text-xs text-[var(--srf-text-secondary)]">{draft.caseDirty && '未保存'}</span>
            <Button
              aria-label="保存"
              type="primary"
              disabled={!writable}
              loading={save.isPending}
              onClick={() => {
                if (!flow.current?.prepareSave()) return message.warning('请先将步骤连线连接成完整的执行顺序')
                caseForm.submit()
              }}
            >
              保存
            </Button>
          </div>
          <fieldset disabled={!writable || save.isPending} className="grid min-w-0 grid-cols-4 gap-3 px-4 max-narrow:grid-cols-2">
            <UiCaseMetadata options={options} disabled={!writable || save.isPending} />
          </fieldset>
        </header>
        {options.error && <Alert type="error" title={getErrorMessage(options.error)} />}
        <div className="grid min-h-[600px] flex-1 grid-cols-[minmax(0,7fr)_minmax(380px,3fr)] gap-3 max-[1100px]:grid-cols-1 max-[1100px]:grid-rows-[400px_660px]">
          <div className="ui-flow-editor flex min-h-0 min-w-0 flex-col">
            <UiExecutionFlow
              ref={flow}
              inlineSave
              items={flowItems}
              storageKey={`ui-flow:steps:${item.caseId}`}
              editable={writable && !save.isPending}
              remapPositionsOnApply
              selectedId={String(selectedStepIndex)}
              onApply={steps.applyStepFlowOrder}
              onAdd={writable && !save.isPending ? steps.addStep : undefined}
              addLabel="添加步骤"
              onSelect={id => {
                setSelectedStepIndex(Number(id))
                setRightTab('steps')
              }}
            />
          </div>
          <aside className={`${libraryCardShellClass} min-w-0`}>
            <div className="ui-inspector-tabs flex flex-none gap-5 border-b border-[var(--srf-card-border)] px-5" role="tablist" aria-label="用例详情面板">
              <button
                type="button"
                role="tab"
                aria-selected={rightTab === 'steps'}
                className={`flex-none cursor-pointer appearance-none border-0 border-b-2 border-transparent bg-transparent px-0 py-3 text-[13px] ${rightTab === 'steps' ? 'border-b-[var(--srf-accent)] font-semibold text-[var(--srf-accent)]' : 'text-[var(--srf-text-secondary)] hover:text-[var(--srf-text)]'}`}
                onClick={() => setRightTab('steps')}
              >
                步骤配置
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={rightTab === 'coverage'}
                className={`inline-flex flex-none cursor-pointer appearance-none items-center gap-1.5 border-0 border-b-2 border-transparent bg-transparent px-0 py-3 text-[13px] ${rightTab === 'coverage' ? 'border-b-[var(--srf-accent)] font-semibold text-[var(--srf-accent)]' : 'text-[var(--srf-text-secondary)] hover:text-[var(--srf-text)]'}`}
                onClick={() => setRightTab('coverage')}
              >
                覆盖与引用（{item.functionLinks.length} / {item.suiteRefs.length}）
                {needsReview && <span className="tp-tone-tag tone-amber">待复核</span>}
              </button>
            </div>
            <div className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden" hidden={rightTab !== 'steps'}>
              <UiStepConfigPanel page={{ ...draft, ...steps, repositoryId, projectId: item.projectId, can }} />
            </div>
            {rightTab === 'coverage' && <CoverageAndRefsPanel item={item} canWrite={writable} />}
          </aside>
        </div>
      </Form>
      <DynamicValuePickerModal
        open={Boolean(target)}
        environmentVars={[]}
        hasEnvironment={false}
        builtinFunctions={uiBuiltinTemplateFunctions}
        formatVariableToken={steps.formatEnvironmentTokenForTarget}
        targetLabel={target ? UI_TEMPLATE_FIELD_LABELS[target.fieldKey] : undefined}
        onInsert={token => { if (target) steps.insertTemplateToken(target.stepIndex, target.fieldKey, token) }}
        onClose={() => draft.setTemplatePickerTarget(null)}
      />
    </div>
  )
}
