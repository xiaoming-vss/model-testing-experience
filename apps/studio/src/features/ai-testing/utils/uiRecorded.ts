import type { FunctionCaseLibraryItem } from '@/services/api'
import type { UiRecordedCaseItem } from '../api/uiRecorded.contract'
import type { UiRecordedLiveStep } from '../api/uiRecordedLive.contract'
import type { LiveConnectionState } from '../hooks/useUiRecordedLiveStream'

export const LIVE_CONN_LABELS: Record<LiveConnectionState, string> = {
  connecting: '正在连接实时画面…',
  live: '实时监控中',
  reconnecting: '画面重连中…',
  unavailable: '实时画面暂不可用（任务仍在后台运行）',
  completed: '本次运行已完成',
}

export const REPLAY_RESULTS: Record<string, string> = {
  not_run: '未执行',
  queued: '排队中',
  claimed: '已领取',
  success: '成功',
  failed: '失败',
  error: '出错',
  canceled: '已取消',
  pending: '等待中',
  running: '运行中',
  skipped: '已跳过',
}

export function liveStepIdentity(step: UiRecordedLiveStep): string {
  return `${step.phase}:${step.functionCaseId}:${step.repairRound ?? 0}:${step.stepOrder}`
}

export function replayEvidence(item: UiRecordedCaseItem) {
  return item.replay?.status === 'not_run' ? null : item.replay
}

export function canImportRecording(item: UiRecordedCaseItem) {
  if (item.coverage !== 'full' && item.coverage !== 'partial') return false
  if (item.status === 'verified' || item.status === 'partial') return item.replay?.status === 'success'
  return item.status === 'suspected_defect' && item.stepsJson.length > 0
}

export function isStepResultOk(
  result?: NonNullable<UiRecordedCaseItem['replay']>['stepResults'][number],
) {
  if (!result) return true
  return result.status ? result.status === 'success' : Boolean(result.success)
}

export function needsWriteAccess(item: FunctionCaseLibraryItem | UiRecordedCaseItem) {
  const fields = 'stepMapping' in item
    ? [item.functionCaseTitle, ...item.stepMapping.map(step => step.sourceAction)]
    : [item.title, item.steps, ...(item.content?.steps.map(step => step.action) ?? [])]
  return /新建|创建|编辑|修改|删除|保存|提交/.test(fields.join(' '))
}
