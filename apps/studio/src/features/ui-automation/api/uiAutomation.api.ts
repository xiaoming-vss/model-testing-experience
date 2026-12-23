import { buildQuery, request, type ListResponse } from '@/shared/api/request'
import type {
  UiCaseFunctionLinkView,
  UiCaseLibraryItem,
  UiCaseFilters,
  UiCaseSummary,
  UiSuiteItemView,
  UiCoverage,
  CreateUiTestCasePayload,
  CreateUiTestSuitePayload,
  UiTestCase,
  UiTestCaseDebugRunPayload,
  UiTestCaseRun,
  RunUiTestSuitePayload,
  UiCaseImportResponse,
  UiTestSuite,
  UiTestSuiteRunReport,
  UiTestSuiteRunSummary,
  UpdateUiTestCasePayload,
  UpdateUiTestSuitePayload,
} from '../types'

export const uiAutomationApi = {
  getProjectUiTestSuites: (projectId: string) =>
    request<ListResponse<UiTestSuite>>(`/v1/projects/${projectId}/ui-test-suites`),
  createProjectUiTestSuite: (projectId: string, body: CreateUiTestSuitePayload) =>
    request<UiTestSuite>(`/v1/projects/${projectId}/ui-test-suites`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  getUiTestSuite: (suiteId: string) => request<UiTestSuite>(`/v1/ui-test-suites/${suiteId}`),
  updateUiTestSuite: (suiteId: string, body: UpdateUiTestSuitePayload) =>
    request<UiTestSuite>(`/v1/ui-test-suites/${suiteId}`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    }),
  deleteUiTestSuite: (suiteId: string) =>
    request<Record<string, never>>(`/v1/ui-test-suites/${suiteId}`, { method: 'DELETE' }),
  runUiTestSuite: (suiteId: string, body: RunUiTestSuitePayload) =>
    request<UiTestSuiteRunSummary>(`/v1/ui-test-suites/${suiteId}/run`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  getUiTestSuiteRuns: (suiteId: string, params: { page?: number; pageSize?: number } = {}) =>
    request<ListResponse<UiTestSuiteRunSummary>>(
      `/v1/ui-test-suites/${suiteId}/runs${buildQuery(params)}`,
    ),
  getUiTestSuiteRun: (suiteRunId: string, signal?: AbortSignal) => request<UiTestSuiteRunSummary>(`/v1/ui-test-suite-runs/${suiteRunId}`, { signal }),
  getUiTestSuiteRunReport: (suiteRunId: string, signal?: AbortSignal) =>
    request<UiTestSuiteRunReport>(
      `/v1/ui-test-suite-runs/${suiteRunId}/report`,
      { signal },
      { normalizeListResponse: false },
    ),
  listProjectUiCases: (projectId: string, filters: UiCaseFilters = {}) => {
    const query = buildQuery(filters)
    const emptyModule = filters.module === '' ? `${query ? '&' : '?'}module=` : ''
    return request<ListResponse<UiCaseLibraryItem>>(`/v1/projects/${projectId}/ui-test-cases${query}${emptyModule}`)
  },
  getProjectUiCaseSummary: (projectId: string) =>
    request<UiCaseSummary>(`/v1/projects/${projectId}/ui-test-cases/summary`),
  getUiCase: (caseId: string) => request<UiTestCase>(`/v1/ui-test-cases/${caseId}`),
  batchInvalidateUiCases: (projectId: string, caseIds: string[], invalidated: boolean) =>
    request<{ caseIds: string[]; updatedCount: number }>(
      `/v1/projects/${projectId}/ui-test-cases/batch-invalidation`,
      { method: 'POST', body: JSON.stringify({ caseIds, invalidated }) },
    ),
  importProjectUiCases: (projectId: string, file: Blob, filename = 'import.yaml') => {
    const formData = new FormData()
    formData.append('file', file, filename)

    return request<UiCaseImportResponse>(`/v1/projects/${projectId}/ui-test-cases/import`, {
      method: 'POST',
      body: formData,
    })
  },
  createProjectUiCase: (projectId: string, body: CreateUiTestCasePayload) =>
    request<UiTestCase>(`/v1/projects/${projectId}/ui-test-cases`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  updateUiCase: (caseId: string, body: UpdateUiTestCasePayload) =>
    request<UiTestCase>(`/v1/ui-test-cases/${caseId}`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    }),
  deleteUiCase: (caseId: string) =>
    request<Record<string, never>>(`/v1/ui-test-cases/${caseId}`, { method: 'DELETE' }),
  debugRunUiCase: (caseId: string, body: UiTestCaseDebugRunPayload) =>
    request<UiTestCaseRun>(`/v1/ui-test-cases/${caseId}/debug-run`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  addUiCaseFunctionLink: (caseId: string, body: { functionCaseId: string; coverage: UiCoverage; limitations?: string }) =>
    request<UiCaseFunctionLinkView>(`/v1/ui-test-cases/${caseId}/function-links`, { method: 'POST', body: JSON.stringify(body) }),
  updateUiCaseFunctionLink: (caseId: string, linkId: string, body: { coverage?: UiCoverage; limitations?: string }) =>
    request<UiCaseFunctionLinkView>(`/v1/ui-test-cases/${caseId}/function-links/${linkId}`, { method: 'PATCH', body: JSON.stringify(body) }),
  deleteUiCaseFunctionLink: (caseId: string, linkId: string) =>
    request<Record<string, never>>(`/v1/ui-test-cases/${caseId}/function-links/${linkId}`, { method: 'DELETE' }),
  reviewUiCaseFunctionLink: (caseId: string, linkId: string) =>
    request<UiCaseFunctionLinkView>(`/v1/ui-test-cases/${caseId}/function-links/${linkId}/review`, { method: 'POST' }),
  listUiSuiteItems: (suiteId: string) => request<ListResponse<UiSuiteItemView>>(`/v1/ui-test-suites/${suiteId}/items`),
  addUiSuiteItems: (suiteId: string, caseIds: string[]) =>
    request<{ addedCount: number; skippedCount: number; items: UiSuiteItemView[] }>(`/v1/ui-test-suites/${suiteId}/items`,
      { method: 'POST', body: JSON.stringify({ caseIds }) }, { normalizeListResponse: false }),
  updateUiSuiteItem: (suiteId: string, itemId: string, enabled: boolean) =>
    request<UiSuiteItemView>(`/v1/ui-test-suites/${suiteId}/items/${itemId}`, { method: 'PATCH', body: JSON.stringify({ enabled }) }),
  reorderUiSuiteItems: (suiteId: string, itemIds: string[]) =>
    request<{ items: UiSuiteItemView[] }>(`/v1/ui-test-suites/${suiteId}/items/order`,
      { method: 'PUT', body: JSON.stringify({ itemIds }) }, { normalizeListResponse: false }),
  deleteUiSuiteItem: (suiteId: string, itemId: string) =>
    request<Record<string, never>>(`/v1/ui-test-suites/${suiteId}/items/${itemId}`, { method: 'DELETE' }),
  getUiTestCaseRun: (runId: string, signal?: AbortSignal) => request<UiTestCaseRun>(`/v1/ui-test-case-runs/${runId}`, { signal }),
}
