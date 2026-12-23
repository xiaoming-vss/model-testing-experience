import { uiDetailHeaderClass } from '../utils/uiDetailClasses'
import { libraryMetaTextClass } from '@/shared/utils/libraryClasses'
import { getRunPollingInterval } from '@/domain/runs/polling'
import { useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { useQuery, useMutation } from '@tanstack/react-query'
import { Alert, Button, Drawer, Form, Spin } from 'antd'
import { ProjectAccessScope } from '@/domain/projects/components/ProjectAccessScope'
import { DynamicValuePickerModal } from '@/domain/projects/components/DynamicValuePickerModal'
import { refreshCoverage } from '@/domain/cases/utils/refreshCoverage'
import { uiBuiltinTemplateFunctions } from '@/shared/constants/templateFunctions'
import { CaseInvalidatedTag } from '@/shared/components/CaseInvalidatedTag'
import { message } from '@/shared/utils/feedback'
import { api } from '@/services/api'
import { getErrorMessage } from '@/utils/format'
import { UiExecutionFlow, type UiExecutionFlowHandle } from '../components/UiExecutionFlow'
import { UiRunInspector } from '../components/UiRunInspector'
import { UiStepConfigPanel } from '../components/UiStepConfigPanel'
import { UiCaseBindings } from '../components/UiCaseBindings'
import { UiCaseMetadata } from '../components/UiCaseMetadata'
import { UiBreadcrumb } from '../components/UiBreadcrumb'
import { UiEnvironmentSelect } from '../components/UiEnvironmentSelect'
import { UiMissingVariablesModal } from '../components/UiMissingVariablesModal'
import { useUiEnvironment } from '../hooks/useUiEnvironment'
import { useUiCaseOptions } from '../hooks/useUiCaseOptions'
import { useUiCaseDebug } from '../hooks/useUiCaseDebug'
import { useRunRecovery } from '../hooks/useRunRecovery'
import { useUiCaseDraft } from '../hooks/useUiCaseDraft'
import { useUiCaseSteps } from '../hooks/useUiCaseSteps'
import { UI_TEMPLATE_FIELD_LABELS } from '../utils/detailView'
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

function Editor({ item }: { item: UiTestCase }) {
  const [bindings, setBindings] = useState(false)
  const env = useUiEnvironment(item.projectId)
  const options = useUiCaseOptions(item.projectId)
  const recovery = useRunRecovery(env)
  const debug = useUiCaseDebug(env, item.caseId, recovery.handleRunError)
  const draft = useUiCaseDraft()
  const { caseForm, watchedSteps, selectedStepIndex, setSelectedStepIndex, templatePickerTarget: target } = draft
  const flow = useRef<UiExecutionFlowHandle>(null)
  const writable = env.can('write')
  const steps = useUiCaseSteps(draft, writable)
  const save = useMutation({
    mutationFn: (values: UiTestCaseFormValues) => api.updateUiCase(item.caseId, {
      name: values.name.trim(), module: values.module?.trim() ?? '', softwareRepositoryId: values.softwareRepositoryId ?? null,
      requirementId: values.requirementId ?? null,
      ...(JSON.stringify(values.steps) !== JSON.stringify(parseStepsJson(item.stepsJson)) && { stepsJson: serializeSteps(values.steps) }),
    }),
    onSuccess: result => {
      env.queryClient.setQueryData(['uiCase', item.caseId], result)
      draft.setCaseDirty(false)
      void refreshCoverage(env.queryClient)
      message.success('UI 用例已保存')
    },
    onError: error => message.error(getErrorMessage(error)),
  })
  const flowItems = watchedSteps.map((step, index) => ({
    id: String(index), title: step?.stepName || '未命名步骤', serial: `#${index + 1}`,
    caption: [step?.keyword, step?.locatorType].filter(Boolean).join(' · ') || '待配置', enabled: step?.enabled !== false,
    result: debug.currentRunStepResults.find(result => result.orderNo === index + 1),
  }))
  const repositoryId = Form.useWatch('softwareRepositoryId', caseForm)
  return <div className={`workbench-page tp-surface flex min-h-0 flex-1 flex-col overflow-auto p-3 ${suiteStyles.scope} ${shellStyles.scope}`}>
    <Form form={caseForm} layout="vertical" className="flex min-h-0 flex-1 flex-col gap-3" requiredMark={false}
      initialValues={{ ...item, steps: parseStepsJson(item.stepsJson) }} onValuesChange={() => draft.setCaseDirty(true)}
      onFinish={() => save.mutate(caseForm.getFieldsValue(true))}
      onFinishFailed={({ errorFields }) => {
        const path = errorFields.find(field => field.name[0] === 'steps')?.name
        if (path && typeof path[1] === 'number') {
          steps.setStepConfigTab(path.includes('saveTo') ? 'extract' : 'basic')
          setSelectedStepIndex(path[1])
        }
      }}>
      <header className={uiDetailHeaderClass}>
        <div className="ui-wb-toolbar tp-list-toolbar flex flex-wrap items-center gap-2">
          <UiBreadcrumb name={item.name} /><CaseInvalidatedTag invalidatedAt={item.invalidatedAt} />
          <span className="mr-auto">{draft.caseDirty && '未保存'}</span>
          <Button onClick={() => setBindings(true)}>
            覆盖与引用（{item.functionLinks.length} / {item.suiteRefs.length}）
          </Button>
          <UiEnvironmentSelect environment={env} />
          <Button disabled={!env.can('execute') || !env.resolvedEnvironmentId || Boolean(item.invalidatedAt) || save.isPending}
            loading={debug.debugRunMutation.isPending} onClick={() => {
              if (draft.caseDirty) message.warning('调试运行使用最近一次保存的用例内容')
              debug.startDebug()
            }}>独立调试运行</Button>
          <Button aria-label="保存" type="primary" disabled={!writable} loading={save.isPending} onClick={() => {
            if (!flow.current?.prepareSave()) return message.warning('请先将步骤连线连接成完整的执行顺序')
            caseForm.submit()
          }}>保存</Button>
        </div>
        <fieldset disabled={!writable || save.isPending} className="grid min-w-0 grid-cols-4 gap-3 px-4 max-narrow:grid-cols-2">
          <UiCaseMetadata options={options} disabled={!writable || save.isPending} />
        </fieldset>
      </header>
      {debug.liveUiRunId && debug.currentRun?.status && getRunPollingInterval(debug.currentRun.status) === false &&
        <Alert showIcon type="info" title="执行已结束，正在接收截图等临时产物" />}
      {options.error && <Alert type="error" title={getErrorMessage(options.error)} />}
      <div className="grid min-h-[600px] flex-1 grid-cols-[minmax(0,7fr)_minmax(380px,3fr)] gap-3 max-[1100px]:grid-cols-1 max-[1100px]:grid-rows-[400px_660px]">
        <div className="ui-flow-editor flex min-h-0 min-w-0 flex-col">
          <UiExecutionFlow ref={flow} inlineSave items={flowItems} storageKey={`ui-flow:steps:${item.caseId}`} editable={writable && !save.isPending}
            remapPositionsOnApply selectedId={String(selectedStepIndex)} onApply={steps.applyStepFlowOrder}
            onAdd={writable && !save.isPending ? steps.addStep : undefined} addLabel="添加步骤" onSelect={id => setSelectedStepIndex(Number(id))} />
          <UiStepConfigPanel page={{ ...draft, ...steps, repositoryId, projectId: item.projectId, can: env.can, currentRunStepResults: debug.currentRunStepResults }} />
        </div>
        <UiRunInspector run={debug.currentRun} showStepConfig stepConfigHostRef={steps.setStepConfigHost}
          canStop={env.can('execute')} viewportText="默认视口" screenshotText="默认截图策略"
          refreshing={debug.uiTestCaseRunQuery.isFetching} onRefreshRun={debug.handleRefreshUiRunDetail} />
      </div>
    </Form>
    <Drawer open={bindings} size={440} title="覆盖绑定与测试集引用" className="tp-surface" onClose={() => setBindings(false)}>
      <div className="grid min-w-0 gap-5">
        <UiCaseBindings item={item} canWrite={writable} />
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
    </Drawer>
    <DynamicValuePickerModal open={Boolean(target)} environmentVars={env.pickerEnvironmentVars} hasEnvironment={Boolean(env.resolvedEnvironmentId)}
      environmentLoading={env.environmentVarsQuery.isLoading} builtinFunctions={uiBuiltinTemplateFunctions} formatVariableToken={steps.formatEnvironmentTokenForTarget}
      targetLabel={target ? UI_TEMPLATE_FIELD_LABELS[target.fieldKey] : undefined}
      onInsert={token => { if (target) steps.insertTemplateToken(target.stepIndex, target.fieldKey, token) }} onClose={() => draft.setTemplatePickerTarget(null)} />
    <UiMissingVariablesModal retry={() => debug.startDebug()} page={recovery} />
  </div>
}
