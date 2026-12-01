import { formatCompactTime } from '@/utils/format'
import type { CandidateSummary } from '../api/generationCandidates.contract'

export function selectedMetaText({ selectedIsCurrent, currentCandidateId, summary, candidate }: {
  selectedIsCurrent: boolean
  currentCandidateId?: string | null
  summary?: CandidateSummary
  candidate?: CandidateSummary
}) {
  if (selectedIsCurrent) {
    return currentCandidateId
      ? `当前采用内容${summary ? ` · ${formatCompactTime(summary.createdAt)}` : ''}`
      : '尚未采用'
  }
  return candidate ? `${formatCompactTime(candidate.createdAt)} · 未采用` : '读取候选…'
}
