import { buildQuery, request, type ListResponse } from '@/shared/api/request'
import type {
  AddTestOrderCasesResult,
  CreateTestOrderPayload,
  DispatchTestOrderGraphPayload,
  TestOrder,
  TestOrderEntry,
  TestOrderEntrySummary,
  TestOrderPage,
  TestOrderEntryPage,
  TestOrderEntryFilters,
  TestOrderGraph,
  TestOrderGraphInput,
  TestOrderGraphRun,
  TestOrderGraphRunSummary,
  UpdateTestOrderEntryPayload,
  UpdateTestOrderPayload,
} from '../types'

export const testOrdersApi = {
  getProjectTestOrders: (projectId: string, filters: { sprintId?: string; keyword?: string; page?: number; pageSize?: number } = {}) =>
    request<TestOrderPage>(
      `/v1/projects/${projectId}/test-orders${buildQuery({ ...filters })}`,
    ),
  createTestOrder: (sprintId: string, body: CreateTestOrderPayload) =>
    request<TestOrder>(`/v1/sprints/${sprintId}/test-orders`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  getTestOrder: (orderId: string) => request<TestOrder>(`/v1/test-orders/${orderId}`),
  updateTestOrder: (orderId: string, body: UpdateTestOrderPayload) =>
    request<TestOrder>(`/v1/test-orders/${orderId}`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    }),
  deleteTestOrder: (orderId: string) =>
    request<Record<string, never>>(`/v1/test-orders/${orderId}`, { method: 'DELETE' }),
  getTestOrderEntries: (orderId: string, filters: TestOrderEntryFilters = {}) =>
    request<TestOrderEntryPage>(`/v1/test-orders/${orderId}/entries${buildQuery({
      ...filters, onlyMine: filters.onlyMine ? 'true' : undefined, resume: filters.resume ? 'true' : undefined,
    })}`),
  getTestOrderEntry: (orderId: string, entryId: string) =>
    request<TestOrderEntry>(`/v1/test-orders/${orderId}/entries/${entryId}`),
  lookupTestOrderEntries: (orderId: string, caseIds: string[]) =>
    request<ListResponse<TestOrderEntrySummary>>(`/v1/test-orders/${orderId}/entries/lookup`, {
      method: 'POST', body: JSON.stringify({ caseIds }),
    }),
  addTestOrderCases: (orderId: string, caseIds: string[]) =>
    request<AddTestOrderCasesResult>(`/v1/test-orders/${orderId}/cases`, {
      method: 'POST',
      body: JSON.stringify({ caseIds }),
    }),
  deleteTestOrderEntry: (orderId: string, entryId: string) =>
    request<Record<string, never>>(`/v1/test-orders/${orderId}/entries/${entryId}`, {
      method: 'DELETE',
    }),
  updateTestOrderEntry: (orderId: string, entryId: string, body: UpdateTestOrderEntryPayload) =>
    request<TestOrderEntry>(`/v1/test-orders/${orderId}/entries/${entryId}`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    }),
  batchMarkPassedEntries: (orderId: string, entryIds: string[]) =>
    request<{ markedCount: number; skippedCount: number }>(
      `/v1/test-orders/${orderId}/entries/batch-mark-passed`,
      { method: 'POST', body: JSON.stringify({ entryIds }) },
    ),
  assignTestOrderEntries: (orderId: string, entryIds: string[], assigneeUserId: string) =>
    request<ListResponse<TestOrderEntry>>(`/v1/test-orders/${orderId}/entries/assign`, {
      method: 'POST',
      body: JSON.stringify({ entryIds, assigneeUserId }),
    }),
  getTestOrderGraphInput: (orderId: string) =>
    request<TestOrderGraphInput>(`/v1/test-orders/${orderId}/graph-input`),
  dispatchTestOrderGraph: (orderId: string, body: DispatchTestOrderGraphPayload) =>
    request<TestOrderGraphRun>(`/v1/test-orders/${orderId}/graph-analysis`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  getTestOrderGraphRuns: (orderId: string, params: { page: number; pageSize: number }) =>
    request<ListResponse<TestOrderGraphRunSummary>>(`/v1/test-orders/${orderId}/graph-analysis/runs${buildQuery(params)}`),
  getTestOrderGraphRun: (runId: string) => request<TestOrderGraphRun>(`/v1/test-order-graph-runs/${runId}`),
  deleteTestOrderGraphRun: (runId: string) => request<Record<string, never>>(`/v1/test-order-graph-runs/${runId}`, { method: 'DELETE' }),
  getTestOrderGraph: (orderId: string) =>
    request<TestOrderGraph>(`/v1/test-orders/${orderId}/graph-analysis`),
}
