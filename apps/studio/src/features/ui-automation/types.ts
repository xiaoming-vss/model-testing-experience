export type UiScreenshotPolicy = 'on_failure' | 'after_each_step' | 'never'

export type UiTestSuite = {
  suiteId?: string
  projectId?: string
  itemCount: number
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

export type UiCoverage = 'full' | 'partial'
export type UiCaseFunctionLinkView = {
  linkId: string
  uiCaseId: string
  functionCaseId: string
  functionCaseTitle: string
  functionCaseModule: string
  requirementId: string | null
  requirementName: string | null
  functionCaseInvalidated: boolean
  coverage: UiCoverage
  source: 'generated' | 'manual'
  limitations: string
  needsReview: boolean
  reviewReason: string
  reviewedAt: string | null
  createdAt: string
  updatedAt: string
}
export type UiCaseSuiteRefView = {
  itemId: string
  suiteId: string
  suiteName: string
  orderNo: number
  enabled: boolean
}
export type UiCaseLibraryItem = {
  caseId: string
  projectId: string
  name: string
  softwareRepositoryId: string | null
  softwareRepositoryName: string | null
  requirementId: string | null
  requirementName: string | null
  module: string
  stepCount: number
  invalidatedAt: string | null
  createdAt: string
  updatedAt: string
  functionLinks: UiCaseFunctionLinkView[]
  suiteRefCount: number
}
export type UiSuiteItemView = Omit<UiCaseSuiteRefView, 'suiteName'> & Pick<UiCaseLibraryItem,
  'caseId' | 'module' | 'softwareRepositoryId' | 'softwareRepositoryName' | 'stepCount' | 'invalidatedAt' | 'functionLinks' | 'suiteRefCount'
> & { caseName: string }
export type UiTestCase = UiCaseLibraryItem & {
  stepsJson: UiTestCaseStep[]
  suiteRefs: UiCaseSuiteRefView[]
}
export type UiCaseFilters = {
  softwareRepositoryId?: string
  module?: string
  requirementId?: string
  bindingStatus?: 'all' | 'bound' | 'unbound' | 'needs_review'
  invalidated?: boolean
  keyword?: string
  page?: number
  pageSize?: number
}
export type UiCaseSummary = {
  total: number
  unboundCount: number
  needsReviewCount: number
  invalidatedCount: number
  modules: { name: string; count: number }[]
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
  suiteId?: string
  headless?: boolean
  slowMoMs?: number
  viewportWidth?: number
  viewportHeight?: number
  defaultStepTimeoutMs?: number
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
  suiteId?: string | null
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

export type UiCaseImportResponse = {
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

export type UpdateUiTestSuitePayload = Partial<CreateUiTestSuitePayload>

export type CreateUiTestCasePayload = {
  name: string
  softwareRepositoryId?: string | null
  requirementId?: string | null
  module?: string
  stepsJson: UiTestCaseStep[]
}

export type UpdateUiTestCasePayload = Partial<CreateUiTestCasePayload>
