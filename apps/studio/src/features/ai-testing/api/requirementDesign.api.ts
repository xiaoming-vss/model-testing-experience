import { request } from '@/shared/api/request'

export type RequirementDesignKind = 'requirement_analysis' | 'function' | 'api' | 'ui' | 'perf'
export const requirementDesignApi = {
  configure: (requirementId: string, kind: RequirementDesignKind, body: { newConfiguration: false; requestId?: string }) =>
    request<{ taskId?: string }>(`/v1/requirements/${requirementId}/design/${kind}/configuration`, { method: 'POST', body: JSON.stringify(body) }),
}
