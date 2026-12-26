import type { UiGenerationSourceOptions } from '../api/generationChain.api'

/** Keep the summary and recording dialog on the same usable profile commit. */
export function uiRecordingSource(options?: UiGenerationSourceOptions, repositoryId?: string) {
  const profile = options?.currentProfile
  const repositories = profile?.repositories.filter(item =>
    (item.isFrontend || item.role === 'frontend' || item.role === 'fullstack')
    && item.available && item.commit && !item.profileError,
  ) ?? []
  const preferred = repositoryId ?? options?.defaultRepositoryId ?? profile?.defaultRepositoryId
  const repository = repositories.find(item => item.repositoryId === preferred) ?? repositories[0]
  return { profile, repositories, repository }
}
