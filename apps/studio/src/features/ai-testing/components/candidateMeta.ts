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

export function candidateModeLabel(candidate: CandidateSummary) {
  if (candidate.generationMode === 'trial') return '试生成'
  if (candidate.derivedFromCandidateId) return '编辑派生'
  return '生成'
}

export function generationTooltipText(trialAvailable: boolean) {
  return trialAvailable
    ? '默认当前上游，也可在弹窗改选候选；结果先进入候选，确认采用后用于下游。'
    : '基于当前输入生成，已有内容会保留；结果先进入候选，确认采用后用于下游。'
}

export function candidateLabel(candidate: CandidateSummary) {
  return `候选 ${candidate.candidateId.slice(0, 8)} · ${formatCompactTime(candidate.createdAt)}`
}

export function recordingDockConfig(disabled: boolean, run: () => void) {
  return {
    trialAvailable: false,
    loading: false,
    disabled,
    run,
    label: '录制式 UI 用例生成',
    inlineLabel: '录制生成',
    compactLabel: '录制生成',
    tooltip: '在真实测试环境中录制并验证 UI 用例，结果先进入候选',
  }
}
