import { PlayCircleOutlined, PlusOutlined, SaveOutlined } from '@ant-design/icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, Button, Empty, Form, Input, Popconfirm, Spin, Switch } from 'antd'
import { useEffect, useMemo, useState } from 'react'
import { refreshCoverage } from '@/domain/cases/utils/refreshCoverage'
import { DynamicValuePickerModal } from '@/domain/projects/components/DynamicValuePickerModal'
import { useProjectAccess } from '@/domain/projects/hooks/useProjectAccess'
import { api } from '@/services/api'
import { CaseInvalidatedTag } from '@/shared/components/CaseInvalidatedTag'
import { uiBuiltinTemplateFunctions } from '@/shared/constants/templateFunctions'
import { message } from '@/shared/utils/feedback'
import { getErrorMessage } from '@/utils/format'
import { useUiCaseDebug } from '../hooks/useUiCaseDebug'
import { useUiCaseDraft } from '../hooks/useUiCaseDraft'
import { useUiCaseSteps } from '../hooks/useUiCaseSteps'
import type { UiEnvironment } from '../hooks/useUiEnvironment'
import type { UiSuiteItemView, UiTestCase, UiTestSuite } from '../types'
import { buildUiStepSnapshots, resolveUiReplayConfig } from '../utils/detailRunView'
import { UI_TEMPLATE_FIELD_LABELS } from '../utils/detailView'
import type { UiStepCategoryFilter } from '../utils/stepCategory'
import { parseStepsJson, serializeSteps, type UiTestCaseFormValues } from '../utils/uiTestCaseEditor'
import workbenchStyles from '../styles/ui-suite-workbench.module.css'
import { UiRunConsoleCard } from './UiRunConsoleCard'
import { UiRunReplayStage } from './UiRunReplayStage'
import { UiRunVariables } from './UiRunVariables'
import { UiStepEditor } from './UiStepEditor'

type WorkbenchTab = 'steps' | 'replay' | 'logs' | 'variables'

const STEP_FILTERS: Array<{ value: UiStepCategoryFilter; label: string }> = [
  { value: 'all', label: '全部' },
  { value: 'nav', label: '导航' },
  { value: 'action', label: '操作' },
  { value: 'assert', label: '断言' },
]

function WorkbenchHeader({
  selected, stepCount, enabledStepCount, dirty, writable, saving, debugging, canDebug, activeTab, suiteDisabled,
  onSave, onDebug, onTabChange, onToggleEnabled, onRemoveItem,
}: {
  selected: UiSuiteItemView
  stepCount: number
  enabledStepCount: number
  dirty: boolean
  writable: boolean
  saving: boolean
  debugging: boolean
  canDebug: boolean
  activeTab: WorkbenchTab
  suiteDisabled: boolean
  onSave: () => void
  onDebug: () => void
  onTabChange: (tab: WorkbenchTab) => void
  onToggleEnabled: (enabled: boolean) => void
  onRemoveItem: () => void
}) {
  return (
    <>
      <div className="flex flex-none flex-wrap items-start justify-between gap-3 px-5 pb-3 pt-4">
        <div className="min-w-0 flex-1 space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="m-0 max-w-full truncate text-[17px] font-bold leading-6 text-[var(--srf-text)]">
              {selected.caseName}
            </h2>
            <span className="inline-flex items-center gap-1 rounded-full bg-[var(--srf-hover)] px-2 py-0.5 text-[11px] text-[var(--srf-text-muted)]">
              <span
                className={`h-1.5 w-1.5 rounded-full ${
                  dirty ? 'bg-[var(--app-status-warning-text)]' : 'bg-[var(--srf-result-passed)]'
                }`}
              />
              <span className={dirty ? 'text-[var(--app-status-warning-text)]' : undefined}>
                {dirty ? '未保存' : '已保存'}
              </span>
            </span>
            {selected.invalidatedAt ? (
              <CaseInvalidatedTag invalidatedAt={selected.invalidatedAt} />
            ) : selected.enabled ? (
              <span className="tp-tone-tag tone-green">启用中</span>
            ) : (
              <span className="tp-tone-tag tone-slate">已停用</span>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs text-[var(--srf-text-muted)]">
            <span className="font-mono">#{String(selected.orderNo).padStart(2, '0')}</span>
            {[selected.module, selected.softwareRepositoryName, `共 ${stepCount} 步`].filter(Boolean).map((meta) => (
              <span key={meta} className="inline-flex items-center gap-2">
                <span aria-hidden>·</span>
                <span>{meta}</span>
              </span>
            ))}
          </div>
        </div>

        <div className="flex shrink-0 flex-wrap items-center gap-2">
          <label className="inline-flex h-8 cursor-pointer select-none items-center gap-2 rounded-[var(--srf-radius-control)] border border-[var(--srf-card-border)] px-2.5 text-xs text-[var(--srf-text-secondary)]">
            <span>集内启用</span>
            <Switch
              size="small"
              aria-label={`启用 ${selected.caseName}`}
              checked={selected.enabled}
              disabled={suiteDisabled}
              onChange={onToggleEnabled}
            />
          </label>
          <Button icon={<SaveOutlined />} disabled={!writable || !dirty} loading={saving} onClick={onSave}>
            保存步骤
          </Button>
          <Button
            color="primary"
            variant="outlined"
            icon={<PlayCircleOutlined />}
            loading={debugging}
            disabled={!canDebug}
            onClick={onDebug}
          >
            独立调试运行
          </Button>
          <Popconfirm title="移出引用？" description="保留 UI 用例库中的用例。" onConfirm={onRemoveItem}>
            <Button type="text" danger disabled={suiteDisabled} className="px-2 text-xs">
              移出
            </Button>
          </Popconfirm>
        </div>
      </div>

      <div className="flex flex-none flex-wrap items-center justify-between gap-4 border-b border-[var(--srf-divider)] px-5">
        <div className="ui-inspector-tabs flex items-center gap-5" role="tablist" aria-label="测试集用例工作区">
          {([
            ['steps', '步骤编辑', stepCount],
            ['replay', '执行回放', undefined],
            ['logs', '执行日志', undefined],
            ['variables', '运行变量', undefined],
          ] as const).map(([key, label, count]) => (
            <button
              key={key}
              type="button"
              role="tab"
              aria-selected={activeTab === key}
              className={`inline-flex cursor-pointer items-center gap-1.5 border-0 border-b-2 border-transparent bg-transparent px-0 py-2.5 text-[12.5px] ${
                activeTab === key
                  ? 'border-b-[var(--srf-accent)] font-semibold text-[var(--srf-accent)]'
                  : 'text-[var(--srf-text-secondary)] hover:text-[var(--srf-text)]'
              }`}
              onClick={() => onTabChange(key)}
            >
              <span>{label}</span>
              {count !== undefined ? (
                <span
                  className={`rounded-full px-1.5 font-mono text-[11px] leading-4 ${
                    activeTab === key
                      ? 'bg-[var(--srf-count-badge)] text-[var(--srf-accent-strong)]'
                      : 'bg-[var(--srf-chip)] text-[var(--srf-text-muted)]'
                  }`}
                >
                  {count}
                </span>
              ) : null}
            </button>
          ))}
        </div>
        <span className="text-xs text-[var(--srf-text-muted)]">
          {enabledStepCount} / {stepCount} 步启用
        </span>
      </div>
    </>
  )
}

type WorkbenchProps = {
  selected: UiSuiteItemView
  suite?: UiTestSuite
  caseData: UiTestCase
  environment: UiEnvironment
  canExecute: boolean
  suiteDisabled: boolean
  transitionDir?: 'below' | 'above' | null
  onToggleEnabled: (item: UiSuiteItemView, enabled: boolean) => void
  onRemoveItem: (item: UiSuiteItemView) => void
  onRunError: (error: Error) => void
}

function SuiteCaseWorkbench({
  selected, suite, caseData, environment, canExecute, suiteDisabled, transitionDir, onToggleEnabled, onRemoveItem, onRunError,
}: WorkbenchProps) {
  const [activeTab, setActiveTab] = useState<WorkbenchTab>('steps')
  const [filterCategory, setFilterCategory] = useState<UiStepCategoryFilter>('all')
  const [searchQuery, setSearchQuery] = useState('')
  const [activeSnapshotIdx, setActiveSnapshotIdx] = useState(0)

  const queryClient = useQueryClient()
  const { can } = useProjectAccess(caseData.projectId)
  const writable = can('write')
  const draft = useUiCaseDraft()
  const { caseForm, watchedSteps, templatePickerTarget: target } = draft
  const steps = useUiCaseSteps(draft, writable)
  const debug = useUiCaseDebug(environment, caseData.caseId, onRunError, suite?.suiteId ?? selected.suiteId)
  const replayConfig = resolveUiReplayConfig(debug.currentRun, suite)

  const snapshots = useMemo(() => buildUiStepSnapshots(debug.currentRun?.stepResults ?? []), [debug.currentRun?.stepResults])
  const runKey = debug.currentRun?.runId ?? ''
  useEffect(() => { setActiveSnapshotIdx(0) }, [runKey])
  const safeSnapshotIdx = snapshots.length === 0 ? 0 : Math.min(activeSnapshotIdx, snapshots.length - 1)

  const save = useMutation({
    mutationFn: (values: UiTestCaseFormValues) => api.updateUiCase(caseData.caseId, {
      name: caseData.name,
      module: caseData.module ?? '',
      softwareRepositoryId: caseData.softwareRepositoryId ?? null,
      requirementId: caseData.requirementId ?? null,
      stepsJson: serializeSteps(values.steps),
    }),
    onSuccess: (result) => {
      queryClient.setQueryData(['uiCase', caseData.caseId], result)
      void queryClient.invalidateQueries({ queryKey: ['uiSuiteItems'] })
      draft.setCaseDirty(false)
      void refreshCoverage(queryClient)
      message.success('步骤已保存')
    },
    onError: (error) => message.error(getErrorMessage(error)),
  })

  const canDebug = Boolean(
    canExecute && environment.resolvedEnvironmentId && !selected.invalidatedAt && !debug.debugRunMutation.isPending,
  )

  const motionClass =
    transitionDir === 'below'
      ? workbenchStyles.stageFromBelow
      : transitionDir === 'above'
        ? workbenchStyles.stageFromAbove
        : ''

  const enabledStepCount = watchedSteps.filter((step) => step?.enabled !== false).length

  return (
    <section className={`flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden rounded-[var(--srf-radius-card)] border border-[var(--srf-card-border)] bg-[var(--srf-card)] ${motionClass}`}>
      <WorkbenchHeader
        selected={selected}
        stepCount={watchedSteps.length}
        enabledStepCount={enabledStepCount}
        dirty={draft.caseDirty}
        writable={writable}
        saving={save.isPending}
        debugging={debug.debugRunMutation.isPending}
        canDebug={canDebug}
        activeTab={activeTab}
        suiteDisabled={suiteDisabled}
        onSave={() => caseForm.submit()}
        onDebug={() => { setActiveTab('replay'); debug.startDebug() }}
        onTabChange={setActiveTab}
        onToggleEnabled={(enabled) => onToggleEnabled(selected, enabled)}
        onRemoveItem={() => onRemoveItem(selected)}
      />

      <div className="flex flex-1 min-h-0 flex-col overflow-hidden" hidden={activeTab !== 'steps'}>
        <div className="flex flex-none flex-wrap items-center gap-2 px-5 pb-1 pt-3">
          <div className="inline-flex flex-wrap items-center gap-1">
            {STEP_FILTERS.map((opt) => (
              <button
                key={opt.value}
                type="button"
                className={`tp-chip px-2 text-xs${filterCategory === opt.value ? ' active' : ''}`}
                aria-pressed={filterCategory === opt.value}
                onClick={() => setFilterCategory(opt.value)}
              >
                {opt.label}
              </button>
            ))}
          </div>
          <Input allowClear size="small" value={searchQuery} placeholder="搜索步骤名、定位器或值..." className="ml-auto w-[220px]" onChange={(e) => setSearchQuery(e.target.value)} />
          <Button size="small" onClick={steps.collapseAll} disabled={steps.expandedIndices.size === 0}>全部收起</Button>
          <Button size="small" icon={<PlusOutlined />} disabled={!writable || save.isPending} onClick={steps.addStep}>添加步骤</Button>
        </div>
        <div className="flex-1 min-h-0 overflow-y-auto">
          <Form
            form={caseForm}
            layout="vertical"
            requiredMark={false}
            initialValues={{ ...caseData, steps: parseStepsJson(caseData.stepsJson) }}
            onValuesChange={() => draft.setCaseDirty(true)}
            onFinish={() => save.mutate(caseForm.getFieldsValue(true))}
            onFinishFailed={({ errorFields }) => {
              const path = errorFields.find((field) => field.name[0] === 'steps')?.name
              if (path && typeof path[1] === 'number') {
                setActiveTab('steps')
                setFilterCategory('all')
                setSearchQuery('')
                steps.expandStep(path[1], path.includes('saveTo') ? 'extract' : 'basic')
              }
            }}
          >
            <UiStepEditor
              projectId={caseData.projectId}
              repositoryId={caseData.softwareRepositoryId}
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
          </Form>
        </div>
      </div>

      <div className="min-h-0 flex-1 overflow-auto p-5" hidden={activeTab !== 'replay'}>
        <UiRunReplayStage run={debug.currentRun} snapshots={snapshots} activeIndex={safeSnapshotIdx} {...replayConfig} onActiveIndexChange={setActiveSnapshotIdx} />
      </div>
      <div className="min-h-0 flex-1 overflow-auto p-5" hidden={activeTab !== 'logs'}>
        <UiRunConsoleCard run={debug.currentRun} refreshing={debug.uiTestCaseRunQuery.isFetching} onRefresh={() => void debug.handleRefreshUiRunDetail()} canStop={canExecute} />
      </div>
      <div className="min-h-0 flex-1 overflow-auto p-5" hidden={activeTab !== 'variables'}>
        <UiRunVariables run={debug.currentRun} />
      </div>

      <DynamicValuePickerModal
        open={Boolean(target)}
        environmentVars={environment.environmentVars}
        hasEnvironment={Boolean(environment.resolvedEnvironmentId)}
        builtinFunctions={uiBuiltinTemplateFunctions}
        formatVariableToken={steps.formatEnvironmentTokenForTarget}
        targetLabel={target ? UI_TEMPLATE_FIELD_LABELS[target.fieldKey] : undefined}
        onInsert={(token) => { if (target) steps.insertTemplateToken(target.stepIndex, target.fieldKey, token) }}
        onClose={() => draft.setTemplatePickerTarget(null)}
      />
    </section>
  )
}

type Props = {
  selected?: UiSuiteItemView
  suite?: UiTestSuite
  environment: UiEnvironment
  canExecute: boolean
  disabled: boolean
  transitionDir?: 'below' | 'above' | null
  onToggleEnabled: (item: UiSuiteItemView, enabled: boolean) => void
  onRemoveItem: (item: UiSuiteItemView) => void
  onRunError: (error: Error) => void
}

export function UiSuiteCaseInspector({ selected, suite, environment, canExecute, disabled, transitionDir, onToggleEnabled, onRemoveItem, onRunError }: Props) {
  const activeCaseId = selected?.caseId ?? ''
  const caseQuery = useQuery({
    queryKey: ['uiCase', activeCaseId],
    queryFn: () => api.getUiCase(activeCaseId),
    enabled: Boolean(activeCaseId),
  })

  if (!selected) {
    return (
      <section className="flex min-h-0 min-w-0 flex-1 items-center justify-center rounded-[var(--srf-radius-card)] border border-[var(--srf-card-border)] bg-[var(--srf-card)] p-8">
        <Empty description="请在左侧选择一个引用用例进行步骤编辑或调试运行" />
      </section>
    )
  }
  if (caseQuery.error) {
    return (
      <section className="flex min-h-0 min-w-0 flex-1 flex-col rounded-[var(--srf-radius-card)] border border-[var(--srf-card-border)] bg-[var(--srf-card)] p-5">
        <Alert type="error" title={getErrorMessage(caseQuery.error)} />
      </section>
    )
  }
  if (!caseQuery.data) {
    return (
      <section className="flex min-h-0 min-w-0 flex-1 items-center justify-center rounded-[var(--srf-radius-card)] border border-[var(--srf-card-border)] bg-[var(--srf-card)] p-8">
        <Spin />
      </section>
    )
  }

  return (
    <SuiteCaseWorkbench
      key={caseQuery.data.caseId}
      selected={selected}
      suite={suite}
      caseData={caseQuery.data}
      environment={environment}
      canExecute={canExecute}
      suiteDisabled={disabled}
      transitionDir={transitionDir}
      onToggleEnabled={onToggleEnabled}
      onRemoveItem={onRemoveItem}
      onRunError={onRunError}
    />
  )
}
