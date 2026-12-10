import { useState } from 'react'
import type { InterfaceConfigItem } from '../api/interfaceConfig.api'
import type { ConfigSaveSource, useConfigWorkspace } from './useConfigWorkspace'

type WorkspaceState = ReturnType<typeof useConfigWorkspace>['state']
type SavedReceipt = { candidateId: string; kind: 'create' | 'edit' | 'derive' }

export function savedReceipt(receipt: unknown): SavedReceipt | undefined {
  if (!receipt || typeof receipt !== 'object') return undefined
  const value = receipt as { candidateId?: unknown; kind?: unknown }
  if (typeof value.candidateId !== 'string') return undefined
  if (value.kind !== 'create' && value.kind !== 'edit' && value.kind !== 'derive') return undefined
  return { candidateId: value.candidateId, kind: value.kind }
}

type SaveFn = ReturnType<typeof useConfigWorkspace>['save']
type ConfigList = ReturnType<typeof useConfigWorkspace>['list']

export type RemovalReview = {
  requirementId: string
  view: string
  candidateId?: string
  source?: ConfigSaveSource
  item: InterfaceConfigItem
}

function removalCommand(command?: NonNullable<WorkspaceState['error']>['command']) {
  if (command?.kind !== 'edit' && command?.kind !== 'derive' && command?.kind !== 'create') return
  const id = command.body.removeInterfaceIds?.[0]
  if (!id) return
  return { id, candidateId: command.kind === 'create' ? undefined : command.id }
}

export function useRemovalFlow({
  requirementId, list, reviewConfig, shownId, viewKey, source, canRemove, save, replay, pending, error, setLocalError,
}: {
  requirementId: string
  list?: ConfigList
  reviewConfig?: ConfigList
  shownId?: string
  viewKey: string
  source?: ConfigSaveSource
  canRemove: boolean
  save: SaveFn
  replay: () => Promise<unknown>
  pending?: WorkspaceState['pending']
  error?: WorkspaceState['error']
  setLocalError: (value?: string) => void
}) {
  const [requested, setRequested] = useState<RemovalReview>()
  const [attempted, setAttempted] = useState<RemovalReview>()
  const [removalNotice, setRemovalNotice] = useState<{ interfaceId: string; name: string; candidateId: string; derived: boolean }>()
  const [undoReceipt, setUndoReceipt] = useState<{ candidateId: string; interfaceId: string; name: string }>()
  const visibleRemovalNotice = removalNotice && removalNotice.candidateId === shownId ? removalNotice : undefined
  const undoAlreadyPresent = Boolean(visibleRemovalNotice && list?.interfaceIds.includes(visibleRemovalNotice.interfaceId))
  const canUndoRemoval = Boolean(visibleRemovalNotice) && canRemove && !undoAlreadyPresent
  const visibleUndoReceipt = undoReceipt?.candidateId === shownId ? undoReceipt : undefined
  const undoNotice = visibleUndoReceipt ? `已撤销补回「${visibleUndoReceipt.name}」，接口已恢复至当前已选清单。` : undefined
  const failed = removalCommand(error?.command)
  const inFlight = removalCommand(pending?.command)
  const uncertain = pending?.uncertain ? inFlight : undefined

  function review(id: string): RemovalReview | undefined {
    const item = reviewConfig?.items.find(value => value.interfaceId === id)
    if (!item || (shownId && !source)) return
    return { requirementId, view: viewKey, candidateId: shownId, source, item }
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
    if (!target) {
      setLocalError('未找到该接口的最新定义，请刷新后重试。')
      return
    }
    setLocalError(undefined)
    setUndoReceipt(undefined)
    setRequested(target)
  }

  function completeRemoval(receipt: SavedReceipt, { item }: RemovalReview) {
    setRequested(undefined)
    setAttempted(undefined)
    setUndoReceipt(undefined)
    setRemovalNotice({
      interfaceId: item.interfaceId,
      name: item.name || item.interfaceId,
      candidateId: receipt.candidateId,
      derived: receipt.kind === 'derive',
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
    const receipt = savedReceipt(await replay())
    if (receipt && attempted?.requirementId === requirementId && attempted.item.interfaceId === uncertain.id &&
      attempted.candidateId === uncertain.candidateId) completeRemoval(receipt, attempted)
  }

  async function undoRemoval() {
    if (!visibleRemovalNotice || !canUndoRemoval) return
    const receipt = savedReceipt(await save({ addInterfaceIds: [visibleRemovalNotice.interfaceId] }))
    if (receipt) {
      const { interfaceId, name } = visibleRemovalNotice
      setRemovalNotice(undefined)
      setUndoReceipt({ candidateId: receipt.candidateId, interfaceId, name })
    }
  }

  return {
    removalTarget,
    pendingReview,
    removalUncertain: Boolean(pendingReview && uncertain),
    closeRemoval: () => setRequested(undefined),
    versionChanged,
    needsReview,
    canConfirmRemoval,
    reviewUnavailable: Boolean(openReview && !pendingReview && !currentReview),
    visibleRemovalNotice,
    setRemovalNotice,
    undoNotice,
    undoAlreadyPresent,
    canUndoRemoval,
    removalFailure: Boolean(openReview && !pendingReview && failedReview?.id === openReview.item.interfaceId),
    retryId,
    visibleUndoReceipt,
    requestRemoval,
    confirmRemoval,
    retryRemoval,
    replayRemoval: uncertain ? retryRemoval : undefined,
    undoRemoval,
    dismissUndo: () => setUndoReceipt(undefined),
  }
}
