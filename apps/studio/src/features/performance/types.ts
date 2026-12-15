export type PerfDataFile = {
  fileId: string
  filename: string
  size: number
  sha256: string
  testDataVersion?: number
  sourceFilename?: string
}

export type PerfCaseSummary = {
  caseId: string
  projectId: string
  suiteId: string
  orderNo: number
  name: string
  version: number
  dataFiles: PerfDataFile[]
  createdAt?: string
  updatedAt?: string
  invalidatedAt?: string | null
}

export type PerfSuiteCase = PerfCaseSummary & {
  yaml: string
}

export type PerfCase = PerfCaseSummary & {
  yaml: string
  createdBy: string
}

export type CreatePerfCasePayload = {
  name: string
  yaml: string
  dataFileIds?: string[]
  suiteId?: string
  orderNo?: number
}

export type UpdatePerfCasePayload = {
  name?: string
  yaml?: string
  dataFileIds?: string[]
  testDataFileId?: string
  replaceDataFileId?: string
}

export type PerfRunStatus =
  | 'queued'
  | 'running'
  | 'stopping'
  | 'completed'
  | 'failed'
  | 'stopped'
  | 'canceled'

export type PerfRunOutcome =
  | 'passed'
  | 'threshold_failed'
  | 'inconclusive'
  | 'execution_error'
  | 'stopped'

export type PerfMonitoringSnapshot = {
  connectionId: string
  name: string
  remoteWriteUrl: string
}

export type PerfRunSummary = {
  sprintId?: string | null
  sprintName?: string
  runId: string
  caseId: string
  projectId: string
  caseVersion: number
  caseName: string
  environmentId: string
  environmentName: string
  monitoringConnectionId: string
  monitoringConnectionName: string
  triggerUserId: string
  triggerType: string
  status: PerfRunStatus
  outcome?: PerfRunOutcome | ''
  flags: string[]
  errorMessage: string
  k6Version: string
  templateVersion: string
  scriptSha256: string
  startedAt?: string
  finishedAt?: string
  durationMs: number
  createdAt?: string
}

export type PerfRun = PerfRunSummary & {
  summary?: Record<string, unknown> | null
  logTail: string
  runner?: Record<string, unknown> | null
  dataFiles: PerfDataFile[]
  monitoring?: PerfMonitoringSnapshot | null
}

export type StartPerfRunPayload = {
  environmentId: string
  monitoringConnectionId: string
  sprintId?: string
}

export type PerfSuiteSummary = {
  suiteId: string
  projectId: string
  name: string
  description: string
  caseCount: number
  stepCount: number
  dataFileCount: number
  loadModels: string[]
  lastRunStatus: PerfRunStatus | ''
  lastRunOutcome: PerfRunOutcome | ''
  createdAt?: string
  updatedAt?: string
}

export type PerfSuite = PerfSuiteSummary & {
  cases: PerfSuiteCase[]
  createdBy: string
}

export type CreatePerfSuitePayload = {
  name: string
  description?: string
}

export type UpdatePerfSuitePayload = Partial<CreatePerfSuitePayload>

export type PerfSuiteRunItemStatus =
  | 'pending'
  | 'queued'
  | 'running'
  | 'completed'
  | 'failed'
  | 'canceled'
  | 'skipped'

export type PerfSuiteRunSummary = {
  suiteRunId: string
  suiteId: string
  projectId: string
  sprintId?: string | null
  sprintName?: string
  suiteName: string
  environmentId: string
  environmentName: string
  monitoringConnectionId: string
  monitoringConnectionName: string
  triggerUserId: string
  triggerType: string
  status: PerfRunStatus
  outcome?: PerfRunOutcome | ''
  totalCount: number
  completedCount: number
  failedCount: number
  skippedCount: number
  errorMessage: string
  startedAt?: string
  finishedAt?: string
  durationMs: number
  createdAt?: string
}

export type PerfSuiteRunItem = {
  itemId: string
  caseId: string
  caseName: string
  orderNo: number
  status: PerfSuiteRunItemStatus
  outcome?: PerfRunOutcome | ''
  childRunId: string
  errorMessage: string
  startedAt?: string
  finishedAt?: string
  durationMs: number
  summary?: Record<string, unknown> | null
  load?: Record<string, unknown> | null
  logTail: string
  flags: string[]
  k6Version: string
}

export type PerfSuiteRun = PerfSuiteRunSummary & {
  items: PerfSuiteRunItem[]
}

export type StartPerfSuiteRunPayload = StartPerfRunPayload & { sprintId: string }

export type MonitoringAuthType = 'none' | 'basic' | 'bearer' | 'headers'

export type MonitoringAuthPayload = {
  type: MonitoringAuthType
  username?: string
  password?: string
  token?: string
  headers?: Record<string, string>
}

export type MonitoringConnection = {
  connectionId: string
  projectId: string
  name: string
  remoteWriteUrl: string
  remoteWriteAuthType: MonitoringAuthType
  hasRemoteWriteCredentials: boolean
  enabled: boolean
  createdAt?: string
  updatedAt?: string
}

export type CreateMonitoringConnectionPayload = {
  name: string
  remoteWriteUrl: string
  remoteWriteAuth?: MonitoringAuthPayload
  enabled?: boolean
}

export type UpdateMonitoringConnectionPayload = Partial<CreateMonitoringConnectionPayload>

export type ReportStep = {
  stepId: string
  scenario: string
  name: string
  method: string
  pathTemplate: string
  values: Record<string, number | null>
}

export type PerfReport = {
  runId: string
  startedAt: string | null
  finishedAt: string | null
  liveError?: string
  live: Partial<Record<"iterations" | "requests" | "failed" | "qps" | "avg" | "p95" | "p99", number>>
  asOf: string | null
  archiveStatus: string
  archiveError: string
  steps: ReportStep[]
  criteria: { metric: string; expression: string; passed: boolean | null; actual: number | null }[]
  confirmed: boolean
  load: string
}

export type ReportTrend = {
  metric: string
  unit: string
  scenario: string
  stepId: string
  points: [number, number | null][]
}

export type ReportMetrics = {
  runId: string
  from: number
  to: number
  source: 'prometheus' | 'archive' | 'none'
  quality: string
  resolutionSec: number
  warnings: string[]
  series: ReportTrend[]
  totals: { requests?: number; failed?: number }
}
