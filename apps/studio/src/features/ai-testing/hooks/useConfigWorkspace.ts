import { useEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { useProjectAccess } from '@/domain/projects/hooks/useProjectAccess'
import { configExtractionTarget, configLegacySource, interfaceConfigApi, type ConfigChanges, type ConfigContinuation, type ConfigContinuationIdentity, type ConfigExtractionTarget, type ConfigRunBase, type InterfaceConfigCandidate } from '../api/interfaceConfig.api'
import type { CandidateAdoptResult } from '../api/generationCandidates.contract'
import { configDetailKey, configErrorLabel, useConfigContinuation, useInterfaceConfig } from './useInterfaceConfig'

export type InterfaceConfigWorkspaceProps = {
  actorId?: string
  projectId: string
  requirementId: string
  open: boolean
  onClose: () => void
  chooseConnection: () => Promise<string>
  onOpenExtraction: (target: ConfigExtractionTarget) => void
  onRecordExtraction?: (identity: ConfigContinuationIdentity) => void
  inspectorContainer?: HTMLElement | null
  inspectorActionContainer?: HTMLElement | null
}

export type ConfigSaveSource = Extract<ConfigRunBase, { kind: 'candidate' }>

export function configSaveSource(detail?: InterfaceConfigCandidate): ConfigSaveSource | undefined {
  if (!detail?.currentAttemptId || !detail.candidateToken) return
  return { kind: 'candidate', candidateId: detail.candidateId, expectedAttemptId: detail.currentAttemptId,
    expectedCandidateToken: detail.candidateToken }
}

function configVersionView({ current, adoption, candidate, candidateId }: ReturnType<typeof useInterfaceConfig>) {
  const expected = adoption.awaitingAdoption
  const slot = expected ? undefined : current.data
  const currentId = expected?.candidateId ?? slot?.candidateId
  const isCurrentView = !candidateId || currentId === candidateId
  const seed = isCurrentView && !slot?.candidateId ? slot?.legacySeed : undefined
  const selected = candidate.data
  return {
    slot, currentId, isCurrentView, seed, selected,
    shownId: isCurrentView ? currentId : candidateId,
    list: isCurrentView ? slot?.interfaceConfig ?? seed?.interfaceConfig : selected?.interfaceConfig,
    awaitingCurrent: isCurrentView && Boolean(expected),
    readError: isCurrentView ? current.error : candidate.error,
  }
}

export function useConfigWorkspace({ actorId, projectId, requirementId, open, chooseConnection, onOpenExtraction, onRecordExtraction }: InterfaceConfigWorkspaceProps) {
  const client = useQueryClient()
  const { can } = useProjectAccess(projectId)
  const state = useInterfaceConfig(requirementId, actorId, open)
  const { candidateId, pending, running, submit } = state
  const version = configVersionView(state)
  const { slot, isCurrentView, seed, list, shownId, selected } = version
  const [picking, setPicking] = useState(false)
  const [additions, setAdditions] = useState<string[]>([])
  const [choosing, setChoosing] = useState(false)
  const [localError, setLocalError] = useState<string>()
  const [recentReceipt, setRecentReceipt] = useState<ConfigContinuation>()
  const choiceOpen = useRef(false)
  const mounted = useRef(false)
  useEffect(() => { mounted.current = true; return () => { mounted.current = false } }, [])
  const recovery = useConfigContinuation(requirementId, actorId, undefined, open && Boolean(slot?.candidateId))
  const canWrite = Boolean(slot?.capabilities?.unifiedEnabled) && can('write')
  const canGenerate = Boolean(slot?.capabilities?.unifiedEnabled && slot.capabilities.matchEnabled) && can('execute')
  const canReview = Boolean(slot?.capabilities?.unifiedEnabled) && can('review')
  const editable = !isCurrentView && selected?.editable && selected.disposition === 'available'
  const busy = Boolean(pending || choosing)
  const selectionBusy = busy && !state.adoption.awaitingAdoption
  const canChange = canWrite && (isCurrentView || Boolean(selected?.disposition === 'available'))
  const canAdopt = canReview && !isCurrentView && selected?.disposition === 'available' &&
    Boolean(list?.items.length && list.items.every(item => item.availability === 'available'))
  const serverReceipt = recovery.data
  const immediateError = serverReceipt && !serverReceipt.attemptId && recentReceipt?.contentToken === serverReceipt.contentToken
    ? recentReceipt.errorMessage : undefined
  const recovered = serverReceipt ? { ...serverReceipt, errorMessage: immediateError ?? serverReceipt.errorMessage } : recentReceipt
  const continuation = isCurrentView && recovered?.candidateId === slot?.candidateId && recovered?.contentToken === slot?.currentToken
    ? recovered : null
  const base: ConfigRunBase | undefined = !isCurrentView
    ? selected?.currentAttemptId ? { kind: 'candidate', candidateId: selected.candidateId, expectedAttemptId: selected.currentAttemptId, expectedCandidateToken: selected.candidateToken } : undefined
    : slot?.candidateId ? { kind: 'current', expectedCurrentToken: slot.currentToken }
      : seed ? { kind: 'legacy', legacySource: configLegacySource(seed) } : undefined

  function openExtraction(result: ConfigContinuation) {
    const target = configExtractionTarget(result)
    if (mounted.current && target) onOpenExtraction(target)
  }

  function cancelPicking() {
    setPicking(false)
    setAdditions([])
  }

  function selectVersion(id?: string) {
    if (selectionBusy || picking) return
    setLocalError(undefined)
    state.setCandidateId(id)
  }

  async function withConnection(action: (id: string) => Promise<void>) {
    if (choiceOpen.current) return
    choiceOpen.current = true
    setChoosing(true)
    setLocalError(undefined)
    try {
      await action(await chooseConnection())
    } catch (reason) {
      const message = configErrorLabel(reason)
      if (!['已取消操作', '已取消上一次操作', '页面已关闭'].includes(message)) setLocalError(message)
    } finally {
      choiceOpen.current = false
      setChoosing(false)
    }
  }

  function generate(retryAttemptId?: string) {
    if (!canGenerate || busy || running || (candidateId && !isCurrentView && !base)) return
    void withConnection(async connectionId => {
      await submit({ kind: 'run', body: retryAttemptId ? { connectionId, retryAttemptId } : { connectionId, base } })
    })
  }

  async function save({ addInterfaceIds, removeInterfaceIds, graph }: ConfigChanges, pinned?: ConfigSaveSource) {
    if (!canChange || busy) return
    if (pinned && pinned.candidateId !== shownId) return
    const added = addInterfaceIds?.filter(id => !list?.interfaceIds.includes(id))
    const removed = removeInterfaceIds?.filter(id => list?.interfaceIds.includes(id))
    if (!added?.length && !removed?.length && !graph) return
    const changes = { addInterfaceIds: added, removeInterfaceIds: removed, graph }
    setLocalError(undefined)
    if (!shownId) {
      const receipt = await submit({ kind: 'create', body: { ...changes, legacySource: seed ? configLegacySource(seed) : undefined } })
      if (receipt) cancelPicking()
      return receipt
    }
    try {
      const source = pinned ?? configSaveSource(isCurrentView
        ? await client.fetchQuery({
            queryKey: configDetailKey(requirementId, shownId),
            queryFn: () => interfaceConfigApi.detail(requirementId, shownId),
          })
        : selected)
      if (!source) { setLocalError('无法读取版本，请刷新后重试。'); return }
      const { candidateId: id, expectedAttemptId, expectedCandidateToken } = source
      const receipt = await submit({ kind: editable ? 'edit' : 'derive', id, body: { ...changes, expectedAttemptId, expectedCandidateToken } })
      if (receipt) cancelPicking()
      return receipt
    } catch (reason) { setLocalError(configErrorLabel(reason)) }
  }

  function showAdoption(result: ConfigContinuation) {
    setRecentReceipt(result)
    openExtraction(result)
  }

  async function acceptAdoption(receipt: CandidateAdoptResult) {
    const identity = { candidateId: receipt.candidateId, contentToken: receipt.contentToken }
    if (mounted.current && !receipt.continuationAttemptId && receipt.continuationError) onRecordExtraction?.(identity)
    const snapshotId = selected?.candidateId === receipt.candidateId ? selected.snapshotId : undefined
    if (snapshotId) showAdoption({ ...identity, snapshotId, errorMessage: receipt.continuationError, attemptId: receipt.continuationAttemptId ?? null })
    else if (receipt.continuationAttemptId || receipt.continuationError) {
      try {
        const recovered = await interfaceConfigApi.continuation(requirementId, identity)
        if (recovered) showAdoption(recovered)
      } catch (reason) { setLocalError(configErrorLabel(reason)) }
    }
  }

  async function adopt(continueAfter?: boolean) {
    if (!canAdopt || !slot || !selected?.currentAttemptId || busy) return
    const identity = {
      action: 'adopt' as const, candidateId: selected.candidateId, expectedCurrentToken: slot.currentToken,
      expectedCandidateToken: selected.candidateToken, expectedAttemptId: selected.currentAttemptId,
    }
    async function commit(connectionId?: string) {
      setLocalError(undefined)
      const receipt = await submit({ kind: 'adopt', body: connectionId ? { ...identity, continueAfter: true, connectionId } : identity })
      if (receipt?.kind === 'adopt') await acceptAdoption(receipt)
    }
    if (continueAfter) await withConnection(commit)
    else await commit()
  }

  async function retryExtraction(connectionId: string) {
    if (!continuation) return
    const receipt = await submit({ kind: 'continueExtraction', body: { connectionId, observed: continuation } })
    if (receipt?.kind === 'continueExtraction' && mounted.current) onOpenExtraction(receipt.target)
  }

  async function replay() {
    const kind = pending?.command.kind
    if (!(kind === 'run' || kind === 'continueExtraction' ? can('execute') : kind === 'adopt' ? canReview : canWrite)) return
    const receipt = await state.replay()
    if (receipt?.kind === 'adopt') await acceptAdoption(receipt)
    if (receipt?.kind === 'continueExtraction' && mounted.current) onOpenExtraction(receipt.target)
    if (receipt?.kind === 'create' || receipt?.kind === 'edit' || receipt?.kind === 'derive') cancelPicking()
    return receipt
  }

  return { state, ...version, can, canChange, canGenerate, canReview, canAdopt,
    editable, busy, selectionBusy, continuation, recovery, picking, setPicking, additions, setAdditions, localError, setLocalError, base,
    openExtraction, cancelPicking, selectVersion, withConnection, generate, save, adopt, retryExtraction, replay }
}
