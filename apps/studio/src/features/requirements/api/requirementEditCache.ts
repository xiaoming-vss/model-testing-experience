import type { QueryClient } from '@tanstack/react-query'

export async function refreshRequirementAfterEdit(
  client: QueryClient,
  requirementId: string,
  documentReplaced: boolean,
  projectId?: string,
) {
  const refreshes = [
    client.invalidateQueries({ queryKey: ['requirement', requirementId], exact: true }),
    client.invalidateQueries({ queryKey: projectId ? ['requirementsPool', projectId] : ['requirementsPool'] }),
  ]
  if (documentReplaced) {
    // The old document's results must disappear even if the next read is slow.
    refreshes.push(
      client.resetQueries({ queryKey: ['generationChain', requirementId] }),
      client.resetQueries({ queryKey: ['candidateWorkflow', requirementId] }),
      client.resetQueries({ queryKey: ['requirementDesignOverview', requirementId], exact: true }),
      client.resetQueries({ queryKey: ['profileCandidateCurrent', requirementId], exact: true }),
    )
  }
  await Promise.all(refreshes)
}
