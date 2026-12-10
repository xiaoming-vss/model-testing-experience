import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import type { InterfaceConfigItem } from '../api/interfaceConfig.api'
import { configRemovalAttemptKey } from './useInterfaceConfig'
import type { ConfigSaveSource, useConfigWorkspace } from './useConfigWorkspace'

type WorkspaceState = ReturnType<typeof useConfigWorkspace>['state']
export type SavedReceipt = {
  candidateId: string
  kind: 'create' | 'edit' | 'derive'
  candidateToken?: string
  currentAttemptId?: string | null
}

export function savedReceipt(receipt: unknown): SavedReceipt | undefined {
  if (!receipt || typeof receipt !== 'object') return undefined
  const value = receipt as { candidateId?: unknown; kind?: unknown; candidateToken?: unknown; currentAttemptId?: unknown }
  if (typeof value.candidateId !== 'string') return undefined
  if (value.kind !== 'create' && value.kind !== 'edit' && value.kind !== 'derive') return undefined
  return {
    candidateId: value.candidateId,
    kind: value.kind,
    candidateToken: typeof value.candidateToken === 'string' ? value.candidateToken : undefined,
    currentAttemptId: typeof value.currentAttemptId === 'string' || value.currentAttemptId === null
      ? value.currentAttemptId : undefined,
  }
}

type SaveFn = ReturnType<typeof useConfigWorkspace>['save']
type ConfigList = ReturnType<typeof useConfigWorkspace>['list']

export type RemovalReview = {
  requirementId: string
  view: string
  candidateId?: string
  fromCurrent: boolean
  editable: boolean
  hadLegacyGraph: boolean
  source?: ConfigSaveSource
  item: InterfaceConfigItem
}

export type RemovalNotice = {
  requirementId: string
  interfaceId: string
  name: string
  candidateId: string
  candidateToken?: string
  currentAttemptId?: string | null
  derived: boolean
  originCandidateId?: string
  itemSource: 'automatic' | 'manual'
  itemAvailability: 'available' | 'unavailable'
  hadLegacyGraph: boolean
  /** True only when re-adding via addInterfaceIds is lossless (manual + available + no legacy graph). */
  losslessUndo: boolean
}

export type RestoredReceipt = {
  candidateId: string
  interfaceId: string
  name: string
  mode: 'undo' | 'manual_readd'
}

export function addCommand(command?: NonNullable<WorkspaceState['error']>['command']) {
  if (command?.kind !== 'edit' && command?.kind !== 'derive' && command?.kind !== 'create') return
  const ids = command.body.addInterfaceIds
  if (!ids?.length) return
  return { ids, candidateId: command.kind === 'create' ? undefined : command.id }
}

function removalCommand(command?: NonNullable<WorkspaceState['error']>['command']) {
  if (command?.kind !== 'edit' && command?.kind !== 'derive' && command?.kind !== 'create') return
  const id = command.body.removeInterfaceIds?.[0]
  if (!id) return
  return { id, candidateId: command.kind === 'create' ? undefined : command.id, kind: command.kind }
}

function hasLegacyGraph(config?: ConfigList) {
  return Boolean(config?.graph && typeof config.graph === 'object')
}

function fallbackAttemptedReview(
  requirementId: string,
  viewKey: string,
  uncertain: NonNullable<ReturnType<typeof removalCommand>>,
  list?: ConfigList,
): RemovalReview {
  const existing = list?.items.find(value => value.interfaceId === uncertain.id)
  return {
    requirementId,
    view: viewKey,
    candidateId: uncertain.candidateId,
    fromCurrent: false,
    editable: uncertain.kind !== 'derive',
    hadLegacyGraph: hasLegacyGraph(list),
    item: existing ?? { interfaceId: uncertain.id, source: 'automatic', availability: 'available' },
  }
}

export function useRemovalFlow({
  actorId, requirementId, list, reviewConfig, shownId, isCurrentView, editable, viewKey, source, canRemove, selectionBusy,
  save, replay, selectVersion, pending, error, setLocalError,
}: {
  actorId?: string
  requirementId: string
  list?: ConfigList
  reviewConfig?: ConfigList
  shownId?: string
  isCurrentView: boolean
  editable: boolean
  viewKey: string
  source?: ConfigSaveSource
  canRemove: boolean
  selectionBusy: boolean
  save: SaveFn
  replay: () => Promise<unknown>
  selectVersion: (id?: string) => boolean
  pending?: WorkspaceState['pending']
  error?: WorkspaceState['error']
  setLocalError: (value?: string) => void
}) {
  const client = useQueryClient()
  const attemptKey = configRemovalAttemptKey(requirementId, actorId)
  const attempted = useQuery<RemovalReview | null>({
    queryKey: attemptKey, queryFn: () => null, enabled: false, gcTime: Infinity,
  }).data ?? undefined
  const setAttempted = (next?: RemovalReview) => {
    client.setQueryData<RemovalReview | null>(attemptKey, next ?? null)
  }

  const [requested, setRequested] = useState<RemovalReview>()
  const [removalNotice, setRemovalNotice] = useState<RemovalNotice>()
  const [restoredReceipt, setRestoredReceipt] = useState<RestoredReceipt>()

  const visibleRemovalNotice = removalNotice && removalNotice.requirementId === requirementId &&
    removalNotice.candidateId === shownId ? removalNotice : undefined
  const undoAlreadyPresent = Boolean(visibleRemovalNotice && list?.interfaceIds.includes(visibleRemovalNotice.interfaceId))
  const noticeVersionMatches = Boolean(
    visibleRemovalNotice && !isCurrentView && source?.candidateId === visibleRemovalNotice.candidateId &&
    (!visibleRemovalNotice.candidateToken || source.expectedCandidateToken === visibleRemovalNotice.candidateToken) &&
    (!visibleRemovalNotice.currentAttemptId || source.expectedAttemptId === visibleRemovalNotice.currentAttemptId),
  )
  const noticeVersionChanged = Boolean(
    visibleRemovalNotice && !visibleRemovalNotice.derived && !undoAlreadyPresent &&
    (isCurrentView || (source?.candidateId === visibleRemovalNotice.candidateId && (
      (visibleRemovalNotice.candidateToken && source.expectedCandidateToken !== visibleRemovalNotice.candidateToken) ||
      (visibleRemovalNotice.currentAttemptId && source.expectedAttemptId !== visibleRemovalNotice.currentAttemptId)
    ))),
  )
  const canUndoRemoval = Boolean(
    visibleRemovalNotice && !visibleRemovalNotice.derived && visibleRemovalNotice.losslessUndo &&
    noticeVersionMatches && canRemove && !undoAlreadyPresent,
  )
  const canReAddManual = Boolean(
    visibleRemovalNotice && !visibleRemovalNotice.derived && !visibleRemovalNotice.losslessUndo &&
    visibleRemovalNotice.itemAvailability === 'available' && noticeVersionMatches && canRemove && !undoAlreadyPresent,
  )
  const visibleRestoredReceipt = restoredReceipt?.candidateId === shownId ? restoredReceipt : undefined
  const restoredNotice = visibleRestoredReceipt
    ? visibleRestoredReceipt.mode === 'undo'
      ? `已撤销移出「${visibleRestoredReceipt.name}」，手动接口已恢复至当前清单。`
      : `已将「${visibleRestoredReceipt.name}」以手动添加方式重新加入当前清单。`
    : undefined

  const failed = removalCommand(error?.command)
  const inFlight = removalCommand(pending?.command)
  const uncertain = pending?.uncertain ? inFlight : undefined

  function review(id: string): RemovalReview | undefined {
    const item = reviewConfig?.items.find(value => value.interfaceId === id)
    if (!item || (shownId && !source)) return
    return {
      requirementId, view: viewKey, candidateId: shownId, fromCurrent: isCurrentView,
      editable: Boolean(editable || !shownId), hadLegacyGraph: hasLegacyGraph(reviewConfig), source, item,
    }
  }

  const openReview = requested?.requirementId === requirementId ? requested : undefined
  const pendingReview = openReview && attempted?.requirementId === requirementId && inFlight?.id === attempted.item.interfaceId &&
    inFlight.candidateId === attempted.candidateId && inFlight.id === openReview.item.interfaceId ? attempted : undefined
  const currentReview = openReview && !pendingReview ? review(openReview.item.interfaceId) : undefined
  const versionChanged = Boolean(openReview && currentReview && (openReview.view !== currentReview.view ||
    openReview.source?.expectedCandidateToken !== currentReview.source?.expectedCandidateToken ||
    openReview.source?.expectedAttemptId !== currentReview.source?.expectedAttemptId))
  const removalTarget = pendingReview ?? currentReview ?? openReview
  const canConfirmRemoval = Boolean(canRemove && currentReview && !inFlight)
  const failedReview = attempted?.requirementId === requirementId && failed?.id === attempted.item.interfaceId &&
    failed.candidateId === attempted.candidateId ? failed : undefined
  const needsReview = versionChanged || Boolean(openReview && !pendingReview && failedReview?.id === openReview.item.interfaceId)
  const retryId = failedReview && failedReview.candidateId === shownId && !uncertain ? failedReview.id : undefined

  function requestRemoval(id: string) {
    if (!canRemove) return
    const target = review(id)
    if (!target) { setLocalError('未找到该接口的最新定义，请刷新后重试。'); return }
    setLocalError(undefined); setRestoredReceipt(undefined); setRequested(target)
  }

  function completeRemoval(receipt: SavedReceipt, target: RemovalReview) {
    const derived = receipt.kind === 'derive'
    const losslessUndo = !derived && target.item.source === 'manual' &&
      target.item.availability === 'available' && !target.hadLegacyGraph
    setRequested(undefined); setAttempted(undefined); setRestoredReceipt(undefined)
    setRemovalNotice({
      requirementId, interfaceId: target.item.interfaceId, name: target.item.name || target.item.interfaceId,
      candidateId: receipt.candidateId, candidateToken: receipt.candidateToken, currentAttemptId: receipt.currentAttemptId,
      derived, originCandidateId: target.candidateId,
      itemSource: target.item.source, itemAvailability: target.item.availability,
      hadLegacyGraph: target.hadLegacyGraph, losslessUndo,
    })
  }

  async function confirmRemoval() {
    if (!removalTarget || !canConfirmRemoval) return
    setAttempted(removalTarget)
    const receipt = savedReceipt(await save({ removeInterfaceIds: [removalTarget.item.interfaceId] }, removalTarget.source, removalTarget.view))
    if (receipt) completeRemoval(receipt, removalTarget)
  }

  async function retryRemoval() {
    if (!uncertain) return
    const cached = attempted?.requirementId === requirementId && attempted.item.interfaceId === uncertain.id &&
      attempted.candidateId === uncertain.candidateId
      ? attempted : fallbackAttemptedReview(requirementId, viewKey, uncertain, reviewConfig ?? list)
    const receipt = savedReceipt(await replay())
    if (receipt) completeRemoval(receipt, cached)
  }

  async function restoreRemoved(mode: 'undo' | 'manual_readd') {
    if (!visibleRemovalNotice || !source) return
    if (mode === 'undo' ? !canUndoRemoval : !canReAddManual) return
    const receipt = savedReceipt(await save({ addInterfaceIds: [visibleRemovalNotice.interfaceId] }, source, viewKey))
    if (receipt) {
      const { interfaceId, name } = visibleRemovalNotice
      setRemovalNotice(undefined)
      setRestoredReceipt({ candidateId: receipt.candidateId, interfaceId, name, mode })
    }
  }

  const canReturnToOrigin = Boolean(visibleRemovalNotice?.derived && visibleRemovalNotice.originCandidateId && !selectionBusy)

  function returnToOrigin() {
    if (!canReturnToOrigin || !visibleRemovalNotice?.originCandidateId) return
    if (selectVersion(visibleRemovalNotice.originCandidateId)) setRemovalNotice(undefined)
  }

  return {
    removalTarget, pendingReview, removalUncertain: Boolean(pendingReview && uncertain),
    closeRemoval: () => setRequested(undefined), versionChanged, needsReview, canConfirmRemoval,
    reviewUnavailable: Boolean(openReview && !pendingReview && !currentReview),
    visibleRemovalNotice, setRemovalNotice, noticeVersionChanged, restoredNotice, undoAlreadyPresent,
    canUndoRemoval, canReAddManual, canReturnToOrigin,
    removalFailure: Boolean(openReview && !pendingReview && failedReview?.id === openReview.item.interfaceId),
    retryId, visibleRestoredReceipt, requestRemoval, confirmRemoval, retryRemoval,
    replayRemoval: uncertain ? retryRemoval : undefined,
    undoRemoval: () => restoreRemoved('undo'),
    reAddManual: () => restoreRemoved('manual_readd'),
    returnToOrigin, dismissRestored: () => setRestoredReceipt(undefined),
  }
}
