import { useState } from 'react'
import { randomId } from '@/shared/utils/crypto'
import type { DependencyGraph } from '../api/apiDependency.contract'
import type { InterfaceConfigItem, MatchReportAction, MatchReportCandidate } from '../api/interfaceConfig.api'
import { interfaceRemovalImpact, type InterfaceRemovalImpact } from '../utils/dependencyGraph'
import type { ConfigSaveSource, useConfigWorkspace } from './useConfigWorkspace'

type WorkspaceState = ReturnType<typeof useConfigWorkspace>['state']
type SavedReceipt = { candidateId: string; kind: 'create' | 'edit' | 'derive' }

export function impactCounts(impact: InterfaceRemovalImpact[]) {
  return {
    scenarios: impact.length,
    steps: impact.reduce((total, item) => total + item.steps.length, 0),
    edges: impact.reduce((total, item) => total + item.edges.length, 0),
  }
}

function savedReceipt(receipt: unknown): SavedReceipt | undefined {
  if (!receipt || typeof receipt !== 'object') return undefined
  const value = receipt as { candidateId?: unknown; kind?: unknown }
  if (typeof value.candidateId !== 'string') return undefined
  if (value.kind !== 'create' && value.kind !== 'edit' && value.kind !== 'derive') return undefined
  return { candidateId: value.candidateId, kind: value.kind }
}
type SaveFn = ReturnType<typeof useConfigWorkspace>['save']
type ConfigList = ReturnType<typeof useConfigWorkspace>['list']
type ConfigGraph = DependencyGraph

type RemovalReview = {
  requirementId: string
  view: string
  candidateId?: string
  source?: ConfigSaveSource
  item: InterfaceConfigItem
  impact: InterfaceRemovalImpact[]
}

function removalCommand(command?: NonNullable<WorkspaceState['error']>['command']) {
  if (command?.kind !== 'edit' && command?.kind !== 'derive' && command?.kind !== 'create') return
  const id = command.body.removeInterfaceIds?.[0]
  if (!id) return
  return { id, candidateId: command.kind === 'create' ? undefined : command.id }
}

export function useRemovalFlow({ requirementId, list, reviewConfig, shownId, viewKey, source, canRemove, save, replay, pending, error, setLocalError }: {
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
  const [removalNotice, setRemovalNotice] = useState<{ interfaceId: string; name: string; candidateId: string; impact: InterfaceRemovalImpact[] }>()
  const [undoReceipt, setUndoReceipt] = useState<{ candidateId: string; interfaceId: string; name: string }>()
  const visibleRemovalNotice = removalNotice && removalNotice.candidateId === shownId ? removalNotice : undefined
  const undoAlreadyPresent = Boolean(visibleRemovalNotice && list?.interfaceIds.includes(visibleRemovalNotice.interfaceId))
  const canUndoRemoval = Boolean(visibleRemovalNotice) && canRemove && !undoAlreadyPresent
  const removalCounts = visibleRemovalNotice ? impactCounts(visibleRemovalNotice.impact) : undefined
  const visibleUndoReceipt = undoReceipt?.candidateId === shownId ? undoReceipt : undefined
  const undoNotice = visibleUndoReceipt
    ? `已把「${visibleUndoReceipt.name}」补回选集；原移除清理的场景步骤和连线没有恢复，需要重新添加。` : undefined
  const failed = removalCommand(error?.command)
  const inFlight = removalCommand(pending?.command)
  const uncertain = pending?.uncertain ? inFlight : undefined

  function review(id: string): RemovalReview | undefined {
    const item = reviewConfig?.items.find(value => value.interfaceId === id)
    if (!item || !reviewConfig?.graph || (shownId && !source)) return
    const impact = interfaceRemovalImpact(reviewConfig.graph, id, ref => reviewConfig.items.find(value => value.interfaceId === ref)?.name || ref)
    return { requirementId, view: viewKey, candidateId: shownId, source, item, impact }
  }

  const openReview = requested?.requirementId === requirementId ? requested : undefined
  const pendingReview = openReview && attempted?.requirementId === requirementId && inFlight?.id === attempted.item.interfaceId &&
    inFlight.candidateId === attempted.candidateId && inFlight.id === openReview.item.interfaceId ? attempted : undefined
  const currentReview = openReview && !pendingReview ? review(openReview.item.interfaceId) : undefined
  const impactChanged = Boolean(openReview && currentReview && (openReview.view !== currentReview.view ||
    openReview.source?.expectedCandidateToken !== currentReview.source?.expectedCandidateToken ||
    openReview.source?.expectedAttemptId !== currentReview.source?.expectedAttemptId))
  const removalTarget = pendingReview ?? currentReview ?? openReview
  const canConfirmRemoval = Boolean(canRemove && currentReview && !inFlight)
  const failedReview = attempted?.requirementId === requirementId && failed?.id === attempted.item.interfaceId &&
    failed.candidateId === attempted.candidateId ? failed : undefined
  const needsReview = impactChanged || Boolean(openReview && !pendingReview && failedReview?.id === openReview.item.interfaceId)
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

  function completeRemoval(receipt: SavedReceipt, { item, impact }: RemovalReview) {
    setRequested(undefined)
    setAttempted(undefined)
    setUndoReceipt(undefined)
    setRemovalNotice({ interfaceId: item.interfaceId, name: item.name || item.interfaceId, candidateId: receipt.candidateId, impact })
  }

  async function confirmRemoval() {
    if (!removalTarget || !canConfirmRemoval) return
    setAttempted(removalTarget)
    const receipt = savedReceipt(await save({ removeInterfaceIds: [removalTarget.item.interfaceId] }, removalTarget.source, removalTarget.view))
    if (receipt) completeRemoval(receipt, removalTarget)
  }

  async function retryRemoval() {
    if (!uncertain) return
    // Replay only the original command and request ID. Its server-side token never changes.
    const receipt = savedReceipt(await replay())
    if (receipt && attempted?.requirementId === requirementId && attempted.item.interfaceId === uncertain.id &&
      attempted.candidateId === uncertain.candidateId) completeRemoval(receipt, attempted)
  }

  async function undoRemoval() {
    if (!visibleRemovalNotice || !canUndoRemoval) return
    const receipt = savedReceipt(await save({ addInterfaceIds: [visibleRemovalNotice.interfaceId] }))
    if (receipt) {
      const interfaceId = visibleRemovalNotice.interfaceId
      const name = visibleRemovalNotice.name
      setRemovalNotice(undefined)
      setUndoReceipt({ candidateId: receipt.candidateId, interfaceId, name })
    }
  }

  return { removalTarget, pendingReview, removalUncertain: Boolean(pendingReview && uncertain),
    closeRemoval: () => setRequested(undefined), impactChanged, needsReview, canConfirmRemoval,
    reviewUnavailable: Boolean(openReview && !pendingReview && !currentReview),
    visibleRemovalNotice, setRemovalNotice, undoNotice, undoAlreadyPresent, canUndoRemoval, removalCounts,
    removalFailure: Boolean(openReview && !pendingReview && failedReview?.id === openReview.item.interfaceId),
    retryId, visibleUndoReceipt, requestRemoval, confirmRemoval, retryRemoval, replayRemoval: uncertain ? retryRemoval : undefined,
    undoRemoval, dismissUndo: () => setUndoReceipt(undefined) }
}

export function useMatchSummaryActions({ graph, canAdd, shownId, save }: {
  graph: ConfigGraph
  canAdd: boolean
  shownId?: string
  save: SaveFn
}) {
  const [focus, setFocus] = useState<{ scenarioId: string; selection?: { type: 'step' | 'edge'; id: string }; nonce: string }>()
  // A located interface that no scenario step uses is not an undone removal, so it keeps
  // its own highlight and is scoped to the candidate that showed it.
  const [located, setLocated] = useState<{ candidateId?: string; interfaceId: string }>()
  const [addedNotice, setAddedNotice] = useState<{ candidateId: string; kind: string; interfaceName: string; actionName: string; uncertain: boolean }>()
  const locatedInterface = located?.candidateId === shownId ? located : undefined
  function locateInterface(
    interfaceId: string,
    scenarioId?: string,
    actionId?: string,
    target: 'action' | 'interface' = 'interface',
    coverageInterfaceIds?: string[],
  ) {
    // Resolve against the graph the canvas renders, which can still be an unsaved draft.
    const candidateInterfaceIds = target === 'action' && coverageInterfaceIds?.length
      ? coverageInterfaceIds
      : [interfaceId]
    const findStep = (item: DependencyGraph['scenarios'][number]) => {
      for (const id of candidateInterfaceIds) {
        const match = item.steps.find(step => step.interfaceId === id)
        if (match) return match
      }
      return undefined
    }
    const expectedScene = graph.scenarios.find(item => item.scenarioId === scenarioId)
    const exact = expectedScene?.steps.find(item => item.stepId === actionId && (target === 'action' || item.interfaceId === interfaceId))
    const expectedStep = exact ?? (expectedScene ? findStep(expectedScene) : undefined)
    const scene = expectedScene && expectedStep ? expectedScene : graph.scenarios.find(item => Boolean(findStep(item)))
    const step = expectedStep ?? (scene ? findStep(scene) : undefined)
    if (scene && step) {
      setLocated(undefined)
      setFocus({ scenarioId: scene.scenarioId, selection: { type: 'step', id: step.stepId }, nonce: randomId() })
      return
    }
    setLocated({ candidateId: shownId, interfaceId })
  }
  async function addInterface(action: MatchReportAction, candidate: MatchReportCandidate) {
    if (!canAdd) return
    const receipt = savedReceipt(await save({ addInterfaceIds: [candidate.interfaceId] }))
    if (receipt) {
      setAddedNotice({
        candidateId: receipt.candidateId,
        kind: receipt.kind,
        interfaceName: candidate.name || candidate.interfaceId,
        actionName: `${action.verb}${action.object}`,
        uncertain: candidate.status === 'needs_choice',
      })
    }
  }
  return { focus, setFocus, locatedInterface, locateInterface, addInterface, setAddedNotice,
    visibleAddedNotice: addedNotice?.candidateId === shownId ? addedNotice : undefined }
}
