import { Form, Switch } from 'antd'
import { createPortal } from 'react-dom'
import { UiStepResultBadge } from './UiStepResultBadge'
import { UiStepEditor } from './UiStepEditor'
import { LeftOutlined, RightOutlined } from '@ant-design/icons'
import { Button } from 'antd'
import type { UiCaseDraft } from '../hooks/useUiCaseDraft'
import type { UiCaseSteps } from '../hooks/useUiCaseSteps'
import type { UiEnvironment } from '../hooks/useUiEnvironment'
import type { UiTestCaseRunStepResult } from '../types'
import { UiElementPicker } from './UiElementPicker'

type StepPanelModel = UiCaseDraft & UiCaseSteps & Pick<UiEnvironment, 'can' | 'projectId'> & {
  repositoryId?: string | null
  currentRunStepResults: UiTestCaseRunStepResult[]
}

export function UiStepConfigPanel({ page }: { page: StepPanelModel }) {
  const {
    stepConfigHost,
    watchedSteps,
    selectedStepIndex,
    setSelectedStepIndex,
    currentRunStepResults,
    stepConfigTab,
    setStepConfigTab,
    can,
    removeStep,
    renderTemplatePickerLabel,
    bindTemplateInputRef,
  } = page

  if (!stepConfigHost) return null

  const stepConfigActions = (
    <div className="ui-wb-pipeline-actions mb-4 flex flex-wrap items-center justify-between gap-1.5">
      <div className="ui-step-header-switches mr-auto flex flex-wrap items-center gap-5">
        <label className="flex items-center gap-1.5 whitespace-nowrap text-xs text-[var(--srf-text-secondary)]"><Form.Item name={[selectedStepIndex, 'enabled']} valuePropName="checked" noStyle><Switch size="small" aria-label="启用步骤" disabled={!can('write')} /></Form.Item>启用</label>
        <label className="flex items-center gap-1.5 whitespace-nowrap text-xs text-[var(--srf-text-secondary)]"><Form.Item name={[selectedStepIndex, 'continueOnFailure']} valuePropName="checked" noStyle><Switch size="small" aria-label="失败后继续" disabled={!can('write')} /></Form.Item>失败后继续</label>
      </div>
    </div>
  )

  return createPortal(<div className="ui-wb-pipeline flex min-h-0 min-w-0 flex-1 flex-col gap-0 overflow-hidden border-0 bg-[var(--srf-card)] p-4 px-5">
    <div className="ui-wb-pipeline-head mb-4 flex flex-wrap items-center justify-between gap-2">
      <div className="ui-wb-pipeline-title inline-flex items-center gap-2 text-[15px] font-bold text-[var(--srf-text)]">
        步骤配置
        {watchedSteps.length > 0 ? <span className="ui-wb-pipeline-chip rounded-full bg-[var(--srf-hover)] px-2 py-0.5 font-[inherit] text-[11px] font-medium leading-4 text-[var(--srf-text-muted)]">#{selectedStepIndex + 1} / {watchedSteps.length}</span> : null}
        {currentRunStepResults.find((result) => result.orderNo === selectedStepIndex + 1) ? <UiStepResultBadge stepResult={currentRunStepResults.find((result) => result.orderNo === selectedStepIndex + 1)!} /> : null}
      </div>
      {can('write') && watchedSteps.length > 0 && <UiElementPicker key={selectedStepIndex} repositoryId={page.repositoryId}
        onSelect={(type, value) => {
          page.caseForm.setFieldValue(['steps', selectedStepIndex, 'locatorType'], type)
          page.caseForm.setFieldValue(['steps', selectedStepIndex, 'locatorValue'], value)
          page.setCaseDirty(true)
        }} />}
      <div className="ui-step-navigation-actions ml-auto flex items-center gap-1">
        <Button size="small" className="text-xs" aria-label="上一个步骤" icon={<LeftOutlined />} disabled={selectedStepIndex <= 0} onClick={() => setSelectedStepIndex(selectedStepIndex - 1)} />
        <Button size="small" className="text-xs" aria-label="下一个步骤" icon={<RightOutlined />} disabled={selectedStepIndex >= watchedSteps.length - 1} onClick={() => setSelectedStepIndex(selectedStepIndex + 1)} />
      </div>
    </div>
    <div id="ui-step-config-body" className="ui-step-details-body flex min-h-0 flex-1 flex-col gap-3 overflow-hidden">
      <UiStepEditor
        projectId={page.projectId}
        watchedSteps={watchedSteps}
        selectedStepIndex={selectedStepIndex}
        activeTab={stepConfigTab}
        onTabChange={setStepConfigTab}
        detailActions={stepConfigActions}
        can={can}
        removeStep={removeStep}
        renderTemplatePickerLabel={renderTemplatePickerLabel}
        bindTemplateInputRef={bindTemplateInputRef}
      />
    </div>
  </div>, stepConfigHost)
}
