import { useQuery } from '@tanstack/react-query'
import { api, listItems } from '@/services/api'

export function useGenerationModels(projectId:string,generateOpen:boolean,connectionId:string) {
  const llmConnections = useQuery({ queryKey: ['llmConnections', projectId, 'select'], queryFn: () => api.getLlmConnections(projectId), enabled: generateOpen })
  const activeModels = listItems(llmConnections.data).filter(item => item.status === 'active')
  const selectedModelId = activeModels.some(item => item.connectionId === connectionId) ? connectionId
    : activeModels.length === 1 ? activeModels[0].connectionId : ''
  return {llmConnections,activeModels,selectedModelId}
}
