import type { RunUiTestSuitePayload, UiTestCaseDebugRunPayload, UiTestCaseRun, UiTestSuiteRunItem, UiTestSuiteRunReport, UiTestSuiteRunSummary } from '@/services/api'

export function buildUiSuiteRunPayload(
  environmentId: string,
  uiTestSuite?: {
    headless?: boolean
    slowMoMs?: number
    viewportWidth?: number
    viewportHeight?: number
    defaultStepTimeoutMs?: number
  } | null,
): RunUiTestSuitePayload {
  const payload: RunUiTestSuitePayload = { environmentId }

  if (uiTestSuite?.headless !== undefined) payload.headless = uiTestSuite.headless
  if (uiTestSuite?.slowMoMs !== undefined) payload.slowMoMs = uiTestSuite.slowMoMs
  if (uiTestSuite?.viewportWidth !== undefined) payload.viewportWidth = uiTestSuite.viewportWidth
  if (uiTestSuite?.viewportHeight !== undefined) payload.viewportHeight = uiTestSuite.viewportHeight
  if (uiTestSuite?.defaultStepTimeoutMs !== undefined) payload.defaultStepTimeoutMs = uiTestSuite.defaultStepTimeoutMs

  return payload
}

export function buildUiSuiteDebugRunPayload(
  environmentId: string,
  uiTestSuite?: {
    headless?: boolean
    slowMoMs?: number
    viewportWidth?: number
    viewportHeight?: number
    defaultStepTimeoutMs?: number
  } | null,
): UiTestCaseDebugRunPayload {
  const payload: UiTestCaseDebugRunPayload = { environmentId }

  if (uiTestSuite?.headless !== undefined) payload.headless = uiTestSuite.headless
  if (uiTestSuite?.slowMoMs !== undefined) payload.slowMoMs = uiTestSuite.slowMoMs
  if (uiTestSuite?.viewportWidth !== undefined) payload.viewportWidth = uiTestSuite.viewportWidth
  if (uiTestSuite?.viewportHeight !== undefined) payload.viewportHeight = uiTestSuite.viewportHeight
  if (uiTestSuite?.defaultStepTimeoutMs !== undefined) payload.defaultStepTimeoutMs = uiTestSuite.defaultStepTimeoutMs

  return payload
}

export function getUiTestCaseRunId(run?: UiTestCaseRun | null) {
  return run?.runId ?? run?.uiTestCaseRunId ?? ''
}

export function getUiTestSuiteRunId(run?: UiTestSuiteRunSummary | UiTestSuiteRunReport | null) {
  return run?.suiteRunId ?? ''
}

export function getUiTestSuiteRunItemKey(item: UiTestSuiteRunItem, index: number) {
  return item.itemId ?? item.caseId ?? `ui-suite-run-item-${index}`
}
