import { useQuery } from '@tanstack/react-query'
import { useProjectRequirementOptions } from '@/domain/projects/hooks/useProjectRequirementOptions'
import { interfaceLibraryApi } from '@/features/interface-library/api/interfaceLibrary.api'
import { listItems } from '@/shared/api/request'
import { normalizeRequirementId } from '@/utils/format'

export function useUiCaseOptions(projectId: string) {
  const repositories = useQuery({
    queryKey: ['softwareRepositories', projectId],
    queryFn: () => interfaceLibraryApi.getSoftwareRepositories(projectId),
    enabled: Boolean(projectId),
  })
  const { allRequirements, allRequirementsQuery } = useProjectRequirementOptions({ activeProjectId: projectId })
  return {
    repositories: listItems(repositories.data).map(repo => ({ label: repo.name, value: repo.softwareRepositoryId })),
    requirements: allRequirements.map(req => ({ label: req.name, value: normalizeRequirementId(req) })),
    error: repositories.error ?? allRequirementsQuery.error,
  }
}
