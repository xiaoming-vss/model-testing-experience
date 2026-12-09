import { useState } from 'react'
import { randomId } from '@/shared/utils/crypto'
import type { DependencyGraph } from '../api/apiDependency.contract'
import type { InterfaceConfigItem, MatchReportAction, MatchReportCandidate } from '../api/interfaceConfig.api'
import { interfaceRemovalImpact, type InterfaceRemovalImpact } from '../utils/dependencyGraph'
import type { useConfigWorkspace } from './useConfigWorkspace'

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

export function useRemovalFlow({ list, shownId, canRemove, save, replay, pending, error, setLocalError }: {
  list?: ConfigList
  shownId?: string
  canRemove: boolean
  save: SaveFn
  replay: () => Promise<unknown>
  pending?: WorkspaceState['pending']
  error?: WorkspaceState['error']
  setLocalError: (value?: string) => void
}) {
  const [removalTarget, setRemovalTarget] = useState<{ item: InterfaceConfigItem; impact: InterfaceRemovalImpact[] }>()
  const [removalNotice, setRemovalNotice] = useState<{ interfaceId: string; name: string; candidateId: string; impact: InterfaceRemovalImpact[] }>()
  const [removalAttempted, setRemovalAttempted] = useState(false)
  const [undoReceipt, setUndoReceipt] = useState<{ candidateId: string; interfaceId: string; name: string }>()
  const visibleRemovalNotice = removalNotice && removalNotice.candidateId === shownId ? removalNotice : undefined
  const undoAlreadyPresent = Boolean(visibleRemovalNotice && list?.interfaceIds.includes(visibleRemovalNotice.interfaceId))
  const canUndoRemoval = Boolean(visibleRemovalNotice) && canRemove && !undoAlreadyPresent
  const removalCounts = visibleRemovalNotice ? impactCounts(visibleRemovalNotice.impact) : undefined
  const visibleUndoReceipt = undoReceipt?.candidateId === shownId ? undoReceipt : undefined
  const undoNotice = visibleUndoReceipt
    ? `已把「${visibleUndoReceipt.name}」补回选集；原移除清理的场景步骤和连线没有恢复，需要重新添加。` : undefined
  const failedRemovalIds = error && (error.command.kind === 'edit' || error.command.kind === 'derive') && error.command.id === shownId
    ? error.command.body.removeInterfaceIds : undefined
  const removalFailure = removalAttempted && Boolean(pending?.uncertain || error)
  function requestRemoval(interfaceId: string) {
    if (!canRemove || !list?.graph) return
    const item = list.items.find(value => value.interfaceId === interfaceId)
    if (!item) {
      setLocalError('未找到该接口的最新定义，请刷新后重试。')
      return
    }
    setLocalError(undefined)
    setRemovalAttempted(false)
    setUndoReceipt(undefined)
    setRemovalTarget({
      item,
      impact: interfaceRemovalImpact(list.graph, interfaceId, id => list.items.find(value => value.interfaceId === id)?.name || id),
    })
  }
  async function confirmRemoval() {
    if (!removalTarget || !canRemove) return
    setRemovalAttempted(true)
    const { item, impact } = removalTarget
    const receipt = savedReceipt(await save({ removeInterfaceIds: [item.interfaceId] }))
    if (receipt) {
      setRemovalTarget(undefined)
      setRemovalAttempted(false)
      setUndoReceipt(undefined)
      setRemovalNotice({ interfaceId: item.interfaceId, name: item.name || item.interfaceId, candidateId: receipt.candidateId, impact })
    }
  }
  async function retryRemoval() {
    if (!removalTarget || !pending?.uncertain) return
    const receipt = savedReceipt(await replay())
    if (receipt) {
      const { item, impact } = removalTarget
      setRemovalTarget(undefined)
      setRemovalAttempted(false)
      setUndoReceipt(undefined)
      setRemovalNotice({ interfaceId: item.interfaceId, name: item.name || item.interfaceId, candidateId: receipt.candidateId, impact })
    }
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
  return { removalTarget, setRemovalTarget, removalAttempted, setRemovalAttempted, visibleRemovalNotice, setRemovalNotice,
    undoNotice, undoAlreadyPresent, canUndoRemoval, removalCounts, removalFailure, failedRemovalIds, visibleUndoReceipt,
    requestRemoval, confirmRemoval, retryRemoval, undoRemoval, dismissUndo: () => setUndoReceipt(undefined) }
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
  function locateInterface(interfaceId: string, scenarioId?: string) {
    // Resolve against the graph the canvas renders, which can still be an unsaved draft.
    const referencesInterface = (item: DependencyGraph['scenarios'][number]) => item.steps.some(step => step.interfaceId === interfaceId)
    const scene = graph.scenarios.find(item => item.scenarioId === scenarioId && referencesInterface(item)) ??
      graph.scenarios.find(referencesInterface)
    const step = scene?.steps.find(item => item.interfaceId === interfaceId)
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
