import { useMutation } from '@tanstack/react-query'
import { functionTestingApi } from '../api/functionTesting.api'
import type { CasePushPreviewItem, CasePushReconcilePayload, FunctionTestCaseZentaoImportResult, ImportFunctionTestCasesToZentaoPayload } from '../types'
import type { TargetValues } from '../utils/casePushModel'

export type CasePushPreviewData = { items: CasePushPreviewItem[]; restoreRequired?: boolean; canConfirmNotApplied?: boolean }

type Args = {
  suiteId: string
  caseIds: string[]
  values: TargetValues | null
  isAlive: () => boolean
  onPreviewSuccess: (data: CasePushPreviewData) => void
  onPushSuccess: (result: FunctionTestCaseZentaoImportResult) => void
  onPreviewError: (failure: unknown) => void
  onPushError: (failure: unknown) => void
  onReconcileSuccess: () => void
  onReconcileError: (failure: unknown) => void
}

/** ZenTao preview, push and unresolved-write reconciliation mutations. */
export function useCasePushMutations({ suiteId, caseIds, values, isAlive, onPreviewSuccess, onPushSuccess, onPreviewError, onPushError, onReconcileSuccess, onReconcileError }: Args) {
  const preview = useMutation({
    mutationFn: (target: TargetValues) => functionTestingApi.previewFunctionCasePush(suiteId, { ...target, caseIds: caseIds.length ? caseIds : undefined }),
    onSuccess: data => { if (isAlive()) onPreviewSuccess(data) },
    onError: failure => { if (isAlive()) onPreviewError(failure) },
  })
  const push = useMutation({
    mutationFn: (body: ImportFunctionTestCasesToZentaoPayload) => functionTestingApi.importFunctionTestCasesToZentao(suiteId, body),
    onSuccess: result => { if (isAlive()) onPushSuccess(result) },
    onError: failure => { if (isAlive()) onPushError(failure) },
  })
  const reconcile = useMutation({
    mutationFn: ({ operationId, body }: { operationId: string; body: CasePushReconcilePayload }) => functionTestingApi.reconcileFunctionCasePush(suiteId, operationId, body),
    onSuccess: () => {
      if (!isAlive()) return
      onReconcileSuccess()
      if (values) preview.mutate(values)
    },
    onError: failure => { if (isAlive()) onReconcileError(failure) },
  })
  return { preview, push, reconcile, busy: preview.isPending || push.isPending || reconcile.isPending }
}
