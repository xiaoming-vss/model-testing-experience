import type { UiRecordedCaseItem } from '../api/uiRecorded.contract'

export function canImportRecording(item: UiRecordedCaseItem) {
  return (item.status === 'verified' || item.status === 'partial') && item.replay?.status === 'success'
}
