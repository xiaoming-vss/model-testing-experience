import type { UiRecordedCaseItem } from '../api/uiRecorded.contract'

export function canImportRecording(item: UiRecordedCaseItem) {
  if (item.coverage !== 'full' && item.coverage !== 'partial') return false
  if (item.status === 'verified' || item.status === 'partial') return item.replay?.status === 'success'
  return item.status === 'suspected_defect' && item.stepsJson.length > 0
}
