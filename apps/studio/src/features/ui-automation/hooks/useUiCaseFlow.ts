import { useRef } from 'react'

import { isCaseInvalidated } from '@/shared/utils/caseInvalidation'
import { message } from '@/shared/utils/feedback'
import { normalizeUiTestCaseId } from '@/utils/format'
import type { FlowItem, UiExecutionFlowHandle } from '../components/UiExecutionFlow'
import { formatUiCaseSerial } from '../utils/detailRunView'
import { DRAFT_CASE_ID, getUiTestCaseStepCount } from '../utils/uiTestCaseEditor'
import type { UiCaseSuite } from './useUiCaseSuite'
import type { UiCaseOrder } from './useUiCaseOrder'
import type { UiCaseDraft } from './useUiCaseDraft'
import type { UiCasePersistence } from './useUiCasePersistence'
import type { UiCaseRuns } from './useUiCaseRuns'

export function useUiCaseFlow(
  suite: UiCaseSuite,
  order: UiCaseOrder,
  draft: UiCaseDraft,
  persistence: UiCasePersistence,
  runs: UiCaseRuns,
) {
  const { can } = suite
  const { visibleCases, orderedCases } = order
  const { draftCase, handleDiscardDraft, handleSelectCase, watchedSteps, flowLevel, caseForm } = draft
  const { confirmDeleteCase } = persistence
  const { currentRunStepResults } = runs
  const stepFlowRef = useRef<UiExecutionFlowHandle>(null)
  const caseFlowRef = useRef<UiExecutionFlowHandle>(null)
  const caseFlowItems: FlowItem[] = visibleCases.map((item, index) => {
    const caseId = normalizeUiTestCaseId(item)
    return {
      id: caseId,
      title: item.name || '未命名用例',
      serial: formatUiCaseSerial(index + 1),
      caption: `${getUiTestCaseStepCount(item)} 个步骤 · 点击进入`,
      enabled: item.enabled !== false,
      invalidated: isCaseInvalidated(item),
      actions: can('write') ? [
        { key: 'open', label: '打开用例', onSelect: () => handleSelectCase(caseId) },
        { key: 'delete', label: '删除用例', danger: true, onSelect: () => confirmDeleteCase(caseId, item.name) },
      ] : undefined,
    }
  })
  if (draftCase) {
    caseFlowItems.push({
      id: DRAFT_CASE_ID, title: draftCase.name || '未保存用例', serial: formatUiCaseSerial(orderedCases.length + 1),
      caption: `${getUiTestCaseStepCount(draftCase)} 个步骤 · 未保存草稿`, enabled: draftCase.enabled !== false,
      actions: can('write') ? [{ key: 'discard', label: '丢弃草稿', danger: true, onSelect: handleDiscardDraft }] : undefined,
    })
  }
  const stepFlowItems: FlowItem[] = watchedSteps.map((step, index) => ({
    id: String(index), title: step?.stepName || '未命名步骤', serial: `#${index + 1}`,
    caption: [step?.keyword, step?.locatorType].filter(Boolean).join(' · ') || '待配置', enabled: step?.enabled !== false,
    result: currentRunStepResults.find((result) => result.orderNo === index + 1),
  }))
  function handleCaseSave() {
    if (flowLevel === 'cases' && caseFlowRef.current) {
      if (!caseFlowRef.current.prepareSave()) message.warning('请先将用例连线连接成完整的执行顺序，再保存')
      return
    }
    if (flowLevel === 'steps' && stepFlowRef.current && !stepFlowRef.current.prepareSave()) {
      message.warning('请先将步骤连线连接成完整的执行顺序，再保存用例')
      return
    }
    caseForm.submit()
  }

  return {
    stepFlowRef, caseFlowRef, caseFlowItems, stepFlowItems, handleCaseSave,
  }
}

export type UiCaseFlow = ReturnType<typeof useUiCaseFlow>
