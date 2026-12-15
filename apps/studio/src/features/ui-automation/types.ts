export type UiScreenshotPolicy = 'on_failure' | 'after_each_step' | 'never'

export type UiTestSuite = {
  suiteId?: string
  projectId?: string
  requirementId?: string | null
  name: string
  description?: string
  headless?: boolean
  slowMoMs?: number
  viewportWidth?: number
  viewportHeight?: number
  defaultStepTimeoutMs?: number
  screenshotPolicy?: UiScreenshotPolicy
  createdAt?: string
  updatedAt?: string
}

export type UiStepSaveSource = 'text' | 'value' | 'attribute' | 'url'

/** 步骤成功后的后置提取：读页面上的值并立即写回环境变量。 */
export type UiStepSaveRule = {
  name: string
  source: UiStepSaveSource
  locatorType?: string
  locatorValue?: string
  attribute?: string
  defaultValue?: string
  trim?: boolean
}

export type UiStepSaveResult = {
  name?: string
  value?: string
  source?: string
  usedDefault?: boolean
}

export type UiStepUsedVariable = {
  name?: string
  value?: string
  orderNo?: number
  secret?: boolean
}

export type UiRunVariableWrite = {
  name?: string
  previousValue?: string | null
  value?: string
  orderNo?: number
  created?: boolean
}

export type UiTestCaseStep = {
  orderNo?: number
  stepName?: string
  keyword?: string
  locatorType?: string
  locatorValue?: string
  operationValue?: string
  expectValue?: string
  comparator?: string
  timeoutMs?: number
  continueOnFailure?: boolean
  enabled?: boolean
  description?: string
  saveTo?: UiStepSaveRule[]
}

export type UiTestCase = {
  caseId?: string
  suiteId?: string
  name: string
  enabled?: boolean
  orderNo?: number
  stepsJson?: string | UiTestCaseStep[]
  createdAt?: string
  updatedAt?: string
  invalidatedAt?: string | null
}

export type UiMissingVariable = {
  caseId?: string
  caseName?: string
  orderNo?: number
  stepName?: string
  field?: string
  name?: string
  kind?: 'environment' | 'builtin'
  reason?: string
}

export type UiTestCaseDebugRunPayload = {
  environmentId: string
  sprintId?: string
  liveDebug?: boolean
}

export type UiRunTestDataFile = { stepNumber: number; filename: string; version: number }

export type UiTestCaseRunStepResult = {
  orderNo?: number
  stepName?: string
  keyword?: string
  status?: 'pending' | 'claimed' | 'running' | 'success' | 'failed' | 'error' | 'canceled' | 'skipped' | string
  success?: boolean
  startedAt?: string
  finishedAt?: string
  durationMs?: number
  actualValue?: string
  screenshotPath?: string
  errorMessage?: string
  saveResults?: UiStepSaveResult[]
  usedVariables?: UiStepUsedVariable[]
}

export type UiTestCaseRun = {
  runId?: string
  caseId?: string
  status?: 'pending' | 'claimed' | 'running' | 'success' | 'failed' | 'error' | 'canceled' | string
  success?: boolean
  errorMessage?: string
  tracePath?: string
  durationMs?: number
  stepResults?: UiTestCaseRunStepResult[]
  usedVariables?: UiStepUsedVariable[]
  variableWrites?: UiRunVariableWrite[]
  testDataFiles?: UiRunTestDataFile[]
  snapshot?: {
    suite?: unknown
  }
  createdAt?: string
  updatedAt?: string
}

export type UiTestSuiteRunItem = {
  itemId?: string
  caseId?: string
  caseName?: string
  orderNo?: number
  status?: 'pending' | 'running' | 'success' | 'failed' | 'error' | 'skipped' | string
  errorMessage?: string
  startedAt?: string
  finishedAt?: string
  durationMs?: number
  testDataFiles?: UiRunTestDataFile[]
  stepResults?: UiTestCaseRunStepResult[]
}

export type UiTestSuiteRunSummary = {
  suiteRunId?: string
  suiteId?: string
  projectId?: string
  requirementId?: string | null
  requirementName?: string
  sprintId?: string | null
  sprintName?: string
  status?: 'pending' | 'claimed' | 'running' | 'success' | 'failed' | 'error' | 'canceled' | string
  totalCount?: number
  successCount?: number
  failedCount?: number
  errorCount?: number
  skippedCount?: number
  tracePath?: string
  errorMessage?: string
  startedAt?: string
  finishedAt?: string
  durationMs?: number
  usedVariables?: UiStepUsedVariable[]
  variableWrites?: UiRunVariableWrite[]
  createdAt?: string
  updatedAt?: string
}

export type UiTestSuiteRunReport = UiTestSuiteRunSummary & {
  items?: UiTestSuiteRunItem[]
}

export type UiTestSuiteImportResult = {
  imported?: number
  importedCaseCount?: number
  importedStepCount?: number
}

export type CreateUiTestSuitePayload = {
  name: string
  description?: string
  headless?: boolean
  slowMoMs?: number
  viewportWidth?: number
  viewportHeight?: number
  defaultStepTimeoutMs?: number
  screenshotPolicy?: UiScreenshotPolicy
}

export type RunUiTestSuitePayload = {
  environmentId: string
  sprintId?: string
}

export type CreateProjectUiTestSuitePayload = CreateUiTestSuitePayload & {
  requirementId?: string | null
}

export type UpdateUiTestSuitePayload = Partial<CreateUiTestSuitePayload> & {
  requirementId?: string | null
}

export type CreateUiTestCasePayload = {
  name: string
  enabled?: boolean
  orderNo?: number
  stepsJson?: string
}

export type UpdateUiTestCasePayload = Partial<CreateUiTestCasePayload>
