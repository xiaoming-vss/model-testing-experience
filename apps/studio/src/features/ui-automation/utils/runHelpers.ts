import type { UiTestCaseRun, UiTestSuiteRunItem, UiTestSuiteRunReport, UiTestSuiteRunSummary } from '@/services/api'

export function getUiTestCaseRunId(run?: UiTestCaseRun | null) {
  return run?.runId ?? ''
}

export function getUiTestSuiteRunId(run?: UiTestSuiteRunSummary | UiTestSuiteRunReport | null) {
  return run?.suiteRunId ?? ''
}

export function getUiTestSuiteRunItemKey(item: UiTestSuiteRunItem, index: number) {
  return item.itemId ?? item.caseId ?? `ui-suite-run-item-${index}`
}
