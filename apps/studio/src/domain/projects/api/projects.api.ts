import { buildQuery, request, requestBlob, type ListResponse } from '@/shared/api/request'
import type {
  CreateTestReportGenerateRunPayload,
  Project,
  ProjectMember,
  ProjectMemberCandidate,
  ProjectRole,
  ProjectUpdatePayload,
  Sprint,
  SprintCreatePayload,
  SprintDailyMetricsSnapshot,
  SprintUpdatePayload,
  TestReportGenerateRun,
  TestReportGenerateRunSummary,
} from '../types'

export const projectsApi = {
  getProjectMembers: (projectId: string) => request<ListResponse<ProjectMember>>(`/v1/projects/${projectId}/members`),
  getProjectMemberCandidates: (projectId: string, params: { search?: string; limit?: number } = {}) =>
    request<ListResponse<ProjectMemberCandidate>>(`/v1/projects/${projectId}/member-candidates${buildQuery(params)}`),
  addProjectMembers: (projectId: string, body: { userIds: string[]; role: Exclude<ProjectRole, 'owner'> }) =>
    request<ListResponse<ProjectMember>>(`/v1/projects/${projectId}/members/batch`, { method: 'POST', body: JSON.stringify(body) }),
  updateProjectMember: (projectId: string, userId: string, role: 'member' | 'viewer' | 'developer') =>
    request<ProjectMember>(`/v1/projects/${projectId}/members/${userId}`, { method: 'PATCH', body: JSON.stringify({ role }) }),
  removeProjectMember: (projectId: string, userId: string) =>
    request(`/v1/projects/${projectId}/members/${userId}`, { method: 'DELETE' }),
  leaveProject: (projectId: string) => request(`/v1/projects/${projectId}/leave`, { method: 'POST' }),
  transferProjectOwnership: (projectId: string, userId: string) =>
    request(`/v1/projects/${projectId}/transfer-ownership`, { method: 'POST', body: JSON.stringify({ userId }) }),
  getProjects: () => request<ListResponse<Project>>('/v1/projects'),
  createProject: (body: Pick<Project, 'name' | 'description'>) =>
    request<Project>('/v1/projects', { method: 'POST', body: JSON.stringify(body) }),
  getProject: (projectId: string) => request<Project>(`/v1/projects/${projectId}`),
  updateProject: (projectId: string, body: ProjectUpdatePayload) =>
    request<Project>(`/v1/projects/${projectId}`, { method: 'PATCH', body: JSON.stringify(body) }),
  deleteProject: (projectId: string) =>
    request<Record<string, never>>(`/v1/projects/${projectId}`, { method: 'DELETE' }),
  getSprints: (projectId: string) => request<ListResponse<Sprint>>(`/v1/projects/${projectId}/sprints`),
  createSprint: (projectId: string, body: SprintCreatePayload) =>
    request<Sprint>(`/v1/projects/${projectId}/sprints`, { method: 'POST', body: JSON.stringify(body) }),
  getSprint: (sprintId: string) => request<Sprint>(`/v1/sprints/${sprintId}`),
  updateSprint: (sprintId: string, body: SprintUpdatePayload) =>
    request<Sprint>(`/v1/sprints/${sprintId}`, { method: 'PATCH', body: JSON.stringify(body) }),
  deleteSprint: (sprintId: string) =>
    request<Record<string, never>>(`/v1/sprints/${sprintId}`, { method: 'DELETE' }),
  getSprintDailyMetricsByDate: (sprintId: string, snapshotDate: string) =>
    request<SprintDailyMetricsSnapshot>(`/v1/sprints/${sprintId}/daily-metrics/${snapshotDate}`),
  getSprintDailyMetrics: (sprintId: string, params: { startDate: string; endDate: string }) =>
    request<ListResponse<SprintDailyMetricsSnapshot>>(
      `/v1/sprints/${sprintId}/daily-metrics?${new URLSearchParams(params).toString()}`,
    ),
  generateSprintDailyMetrics: (sprintId: string, snapshotDate: string, connectionId?: string) =>
    request<SprintDailyMetricsSnapshot>(`/v1/sprints/${sprintId}/daily-metrics/${snapshotDate}`, { method: 'PUT', body: JSON.stringify({ connectionId }) }),
  createTestReportGenerateRun: (projectId: string, body: CreateTestReportGenerateRunPayload) =>
    request<TestReportGenerateRun>(`/v1/projects/${projectId}/test-report-generate-runs`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  getTestReportGenerateRuns: (projectId: string, params: { sprintId: string; page?: number; pageSize?: number }) =>
    request<ListResponse<TestReportGenerateRunSummary>>(
      `/v1/projects/${projectId}/test-report-generate-runs${buildQuery(params)}`,
    ),
  getTestReportGenerateRun: (runId: string) => request<TestReportGenerateRun>(`/v1/test-report-generate-runs/${runId}`),
  deleteTestReportGenerateRun: (runId: string) => request<Record<string, never>>(`/v1/test-report-generate-runs/${runId}`, { method: 'DELETE' }),
  downloadTestReportGenerateRunPdf: (runId: string) => requestBlob(`/v1/test-report-generate-runs/${runId}/pdf`),
}
