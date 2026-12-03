import { useEffect, useRef, useState } from 'react'
import { DEFAULT_PAGE_SIZE } from '@/shared/utils/pagination'
import { randomId } from '@/shared/utils/crypto'
import { notify } from '@/shared/utils/toast'
import { getErrorMessage } from '@/utils/format'
import type { ProjectRole } from '@/domain/projects/types'
import type { CasePushPreviewItem, CasePushReconcilePayload, FunctionTestCaseZentaoImportResult, ImportFunctionTestCasesToZentaoPayload } from '../types'
import { unresolved, type Step, type TargetValues } from '../utils/casePushModel'
import { useCasePushMutations, type CasePushPreviewData } from './useCasePushMutations'

type Args = {
  projectId: string
  suiteId?: string
  caseIds: string[]
  values: TargetValues | null
  setValues: (values: TargetValues | null) => void
  projectRole?: ProjectRole
  canPreview: boolean
}

/** State machine and actions for the three-step ZenTao import flow. */
export function useCasePushWorkflow({ projectId, suiteId, caseIds, values, setValues, projectRole, canPreview }: Args) {
  const [step, setStep] = useState<Step>(1)
  const [maxStep, setMaxStep] = useState<Step>(1)
  const [items, setItems] = useState<CasePushPreviewItem[] | null>(null)
  const [choices, setChoices] = useState<Record<string, number>>({})
  const [feedback, setFeedback] = useState('')
  const [review, setReview] = useState<CasePushPreviewItem | null>(null)
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(DEFAULT_PAGE_SIZE)
  const [attempted, setAttempted] = useState(false)
  const [restoreRequired, setRestoreRequired] = useState(false)
  const [mayConfirm, setMayConfirm] = useState(false)
  const [restoreConfirmed, setRestoreConfirmed] = useState(false)
  const [requestId, setRequestId] = useState(() => randomId())
  const [importedCount, setImportedCount] = useState(0)
  const submitted = useRef<ImportFunctionTestCasesToZentaoPayload | null>(null)
  const alive = useRef(true)
  useEffect(() => { alive.current = true; return () => { alive.current = false } }, [])
  function onPreviewSuccess(data: CasePushPreviewData) {
    setItems(data.items)
    setRestoreRequired(Boolean(data.restoreRequired))
    setMayConfirm(Boolean(data.canConfirmNotApplied))
    setChoices(Object.fromEntries(data.items.flatMap(item => item.mappedRemoteCaseId ? [[item.caseId, item.mappedRemoteCaseId]] : item.candidates.length ? [] : [[item.caseId, 0]])))
    setPage(1)
    setStep(2)
    setMaxStep(2)
  }
  function onPushSuccess(result: FunctionTestCaseZentaoImportResult) {
    const succeeded = result.importedCaseCount ?? 0
    setImportedCount(succeeded)
    setFeedback(result.status === 'success' ? `已推送 ${succeeded} 条用例` : `已推送 ${succeeded} 条，部分用例未完成。请查看下方结果。`)
    const results = new Map((result.items ?? []).map(item => [item.caseId ?? '', item] as const))
    setItems(current => current?.map(item => ({ ...item, operation: results.get(item.caseId) ?? item.operation })) ?? null)
    setPage(1)
    setStep(3)
    setMaxStep(3)
  }
  function onPreviewError(failure: unknown) { if (alive.current) notify.error({ title: '操作未完成', description: getErrorMessage(failure) }) }
  function onPushError(failure: unknown) { if (alive.current) notify.error({ title: '操作未完成', description: `${getErrorMessage(failure)}。可用原请求重试查询结果，系统不会重复发放写许可。` }) }
  function onReconcileError(failure: unknown) { if (alive.current) notify.error({ title: '操作未完成', description: getErrorMessage(failure) }) }
  function onReconcileSuccess() {
    if (!alive.current) return
    setReview(null)
    setFeedback('核对已保存。重新预览后可发起新的推送。')
    setStep(2)
    setMaxStep(current => Math.max(current, 2) as Step)
  }
  const { preview, push, reconcile, busy } = useCasePushMutations({
    projectId, suiteId, caseIds, values, isAlive: () => alive.current,
    onPreviewSuccess, onPushSuccess, onPreviewError, onPushError, onReconcileSuccess, onReconcileError,
  })
  const owner = mayConfirm && projectRole === 'owner'
  const blocked = items?.some(item => unresolved(item.operation)) ?? false
  const missing = items?.some(item => !unresolved(item.operation) && choices[item.caseId] === undefined && !item.mappedRemoteCaseId) ?? true
  const canPush = Boolean(items?.length) && !blocked && !missing && !busy && !feedback && (!restoreRequired || (restoreConfirmed && owner))
  const actionLabel = step === 1 ? '预览并核对' : step === 2 ? attempted ? '用原请求查询／重试' : '确认推送' : '完成'
  const okDisabled = step === 1 ? busy || !canPreview : step === 2 ? busy || !canPush : busy
  function loadPreview(target: TargetValues) {
    setValues(target)
    setItems(null)
    setReview(null)
    setFeedback('')
    setAttempted(false)
    setRestoreConfirmed(false)
    setRequestId(randomId())
    setImportedCount(0)
    setPage(1)
    submitted.current = null
    setStep(1)
    setMaxStep(1)
    preview.mutate(target)
  }
  function refreshPreview() {
    if (!values) return
    setReview(null)
    setFeedback('')
    setAttempted(false)
    setRestoreConfirmed(false)
    setRequestId(randomId())
    setImportedCount(0)
    setPage(1)
    submitted.current = null
    setStep(2)
    setMaxStep(current => Math.max(current, 2) as Step)
    preview.mutate(values)
  }
  function modifyTarget() {
    setItems(null)
    setReview(null)
    setFeedback('')
    setAttempted(false)
    setRestoreConfirmed(false)
    setImportedCount(0)
    setPage(1)
    submitted.current = null
    setStep(1)
    setMaxStep(1)
  }
  function selectStep(next: Step) {
    if (busy || next > maxStep || next === step) return
    if (next === 1) {
      modifyTarget()
      return
    }
    setPage(1)
    setStep(next)
  }
  function submit() {
    if (!values || blocked) return
    // A repeated submit reuses the frozen request so the backend can report the
    // same operations; only a first submit depends on the editable choices.
    const retry = submitted.current
    if (!retry && !canPush) return
    const body = retry ?? { ...values, choices, requestId, ...(restoreRequired ? { restoreConfirmed } : {}), caseIds: caseIds.length ? caseIds : undefined }
    submitted.current = body
    setAttempted(true)
    push.mutate(body)
  }
  function openReview(item: CasePushPreviewItem) {
    setReview(item)
  }
  function closeReview() { setReview(null) }
  function reconcileItem(item: CasePushPreviewItem, body: CasePushReconcilePayload) {
    if (item.operation?.operationId) reconcile.mutate({ operationId: item.operation.operationId, body })
  }
  return {
    step, maxStep, busy, items, choices, setChoices,
    feedback, review, page, pageSize, setPage, setPageSize,
    attempted, restoreRequired, restoreConfirmed, setRestoreConfirmed,
    owner, blocked, actionLabel, okDisabled, importedCount,
    actions: { loadPreview, refreshPreview, modifyTarget, selectStep, submit, openReview, closeReview, reconcileItem },
  }
}

export type CasePushFlowState = ReturnType<typeof useCasePushWorkflow>
