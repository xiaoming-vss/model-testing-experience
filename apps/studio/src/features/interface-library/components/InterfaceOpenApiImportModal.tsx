import { useQueryClient } from '@tanstack/react-query'
import { OpenApiImportModal } from './OpenApiImportModal'
import type { InterfaceDetailPageModel } from '../hooks/useInterfaceDetailPage'

export function InterfaceOpenApiImportModal({ page }: { page: InterfaceDetailPageModel }) {
  const {
    importOpen,
    setImportOpen,
    repositories,
    draft,
    confirmNavigation,
    navigate,
    projectId,
  } = page
  const queryClient = useQueryClient()

  if (!draft) return null

  return (
    <OpenApiImportModal
      open={importOpen}
      repositories={repositories}
      defaultSoftwareRepositoryId={draft.softwareRepositoryId}
      onClose={() => setImportOpen(false)}
      onImported={() => {
        void queryClient.invalidateQueries({ queryKey: ['apiInterfaces'] })
        void queryClient.invalidateQueries({ queryKey: ['softwareRepositories', projectId] })
        void queryClient.invalidateQueries({ queryKey: ['apiInterface', projectId] })
      }}
      onViewLibrary={repositoryId => {
        setImportOpen(false)
        confirmNavigation(() => navigate(`/asset-library?tab=interfaces&softwareRepositoryId=${encodeURIComponent(repositoryId)}`))
      }}
    />
  )
}
