import { useEffect, useState } from 'react'
import type { ApiMatchOutputSources } from '../../api/apiInterfaceMatch.api'
import { apiCandidateYamlHash } from '../../utils/apiCandidateReview'

export function useVerifiedApiCandidateSources(content?: string, sources?: ApiMatchOutputSources) {
  const [verified, setVerified] = useState<{ content: string; sources: ApiMatchOutputSources }>()
  useEffect(() => {
    if (!content || !sources?.contentHash) return
    let active = true
    void apiCandidateYamlHash(content).then((hash) => {
      if (active && hash === sources.contentHash) setVerified({ content, sources })
    }).catch(() => { /* A failed digest leaves the exact-route grouping in place. */ })
    return () => { active = false }
  }, [content, sources])

  return verified?.content === content && verified?.sources === sources ? sources : undefined
}
