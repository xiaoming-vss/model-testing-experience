import { useQuery } from '@tanstack/react-query'
import { api, listItems } from '@/services/api'
import { zentaoMcpApi } from './zentaoMcp.api'
import { mapRemoteOptions } from '../utils/zentaoRemoteOptions'

/** Load the project's ZenTao binding and cascading execution/story options. */
export function useZentaoProjectTarget(projectId: string, enabled: boolean, executionId?: string) {
  const bindingsQuery = useQuery({
    queryKey: ['projectBindings', projectId],
    queryFn: () => api.getProjectBindings(projectId),
    enabled: enabled && Boolean(projectId),
  })
  const binding = listItems(bindingsQuery.data).find(
    (row) => row.provider === 'zentao' && row.status === 'active',
  )
  const remoteProjectId = binding?.remoteResourceId
  const mcpServiceId = binding?.mcpServiceId
  const executionsQuery = useQuery({
    queryKey: ['zentaoMcpExecutions', projectId, mcpServiceId, remoteProjectId],
    queryFn: () => zentaoMcpApi.resources(projectId, 'executions', remoteProjectId!, mcpServiceId),
    enabled: enabled && Boolean(remoteProjectId),
  })
  const storiesQuery = useQuery({
    queryKey: ['zentaoMcpStories', projectId, mcpServiceId, executionId],
    queryFn: () => zentaoMcpApi.resources(projectId, 'stories', executionId!, mcpServiceId),
    enabled: enabled && Boolean(executionId),
  })
  return {
    binding,
    bindingsQuery,
    executionsQuery,
    storiesQuery,
    remoteProjectId,
    executionOptions: mapRemoteOptions(executionsQuery.data?.items),
    storyOptions: mapRemoteOptions(storiesQuery.data?.items),
  }
}
