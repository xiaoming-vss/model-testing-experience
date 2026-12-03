import type { CasePushPreviewItem, FunctionTestCaseZentaoImportItem } from '../types'

export type TargetValues = { productId: number; moduleId: number; executionId: number; storyId: number }
export type Step = 1 | 2 | 3

export const unresolved = (operation?: FunctionTestCaseZentaoImportItem | null) =>
  operation?.status === 'uncertain' || operation?.status === 'pending'

export const hasSameNameCandidates = (item: CasePushPreviewItem) =>
  !item.mappedRemoteCaseId && item.candidates.length > 0

export function summarizeChoices(items: CasePushPreviewItem[], choices: Record<string, number>) {
  const stats = { new: 0, update: 0, bind: 0, missing: 0, pending: 0 }
  for (const item of items) {
    const choice = choices[item.caseId]
    if (unresolved(item.operation)) stats.pending += 1
    else if (item.mappedRemoteCaseId) stats.update += 1
    else if (choice === undefined) stats.missing += 1
    else if (choice === 0) stats.new += 1
    else stats.bind += 1
  }
  return stats
}

export function summarizeResult(items: CasePushPreviewItem[], choices: Record<string, number>, importedCount: number) {
  const pendingCount = items.filter(item => unresolved(item.operation)).length
  const failedCount = items.filter(item => item.operation?.status === 'failed').length
  const skippedCount = items.filter(item => item.operation?.status === 'skipped').length
  const succeeded = items.filter(item => item.operation?.status === 'success')
  const successNew = succeeded.filter(item => item.operation?.action
    ? item.operation.action === 'create'
    : !item.mappedRemoteCaseId && choices[item.caseId] === 0).length
  const successUpdate = succeeded.length - successNew
  const incompleteCount = failedCount + skippedCount
  const unsettledText = [
    pendingCount ? `${pendingCount} 条待核对` : '',
    failedCount ? `${failedCount} 条失败` : '',
    skippedCount ? `${skippedCount} 条未推送` : '',
  ].filter(Boolean).join(' · ') || '全部完成'
  return {
    pendingCount,
    failedCount,
    skippedCount,
    incompleteCount,
    successNew,
    successUpdate,
    unsettledText,
    resultTitle: importedCount > 0 ? `推送完成，${importedCount} 条已写入禅道` : '推送结果',
  }
}

export function remoteOptionText(options: { label: string; value: string }[], id?: number) {
  const label = options.find(option => Number(option.value) === id)?.label
  if (label) return label
  return id != null ? `#${id}` : '—'
}
