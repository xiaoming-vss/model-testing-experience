import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { useQueryClient, type QueryClient } from '@tanstack/react-query'
import { useProjectAccess } from '@/domain/projects/hooks/useProjectAccess'
import {
  configExtractionTarget,
  configLegacySource,
  interfaceConfigApi,
  type ConfigChanges,
  type ConfigContinuation,
  type ConfigContinuationIdentity,
  type ConfigExtractionTarget,
  type ConfigRunBase,
  type InterfaceConfigCandidate,
  type InterfaceConfigCurrent,
} from '../api/interfaceConfig.api'
import type { CandidateAdoptResult } from '../api/generationCandidates.contract'
import {
  configCurrentKey,
  configDetailKey,
  configErrorLabel,
  isCurrentConfigSource,
  readyConfigCandidate,
  useConfigContinuation,
  useInterfaceConfig,
} from './useInterfaceConfig'
import {
  resolveRunBody,
  useConnectionSession,
  type GenerateRequest,
  type LatestViewState,
  type RunSnapshot,
} from './useConfigConnectionSession'

export type InterfaceConfigWorkspaceProps = {
  actorId?: string
  projectId: string
  requirementId: string
  open: boolean
  onClose: () => void
  chooseConnection: (options?: { alwaysConfirm?: boolean; signal?: AbortSignal }) => Promise<string>
  onOpenExtraction: (target: ConfigExtractionTarget) => void
  onRecordExtraction?: (identity: ConfigContinuationIdentity) => void
  inspectorContainer?: HTMLElement | null
  inspectorActionContainer?: HTMLElement | null
}

export type ConfigSaveSource = Extract<ConfigRunBase, { kind: 'candidate' }>

export function configSaveSource(detail?: InterfaceConfigCandidate): ConfigSaveSource | undefined {
  if (!detail?.currentAttemptId || !detail.candidateToken) return
  return {
    kind: 'candidate',
    candidateId: detail.candidateId,
    expectedAttemptId: detail.currentAttemptId,
    expectedCandidateToken: detail.candidateToken,
  }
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

function deriveRunBase({ isCurrentView, selected, slot, seed }: ReturnType<typeof configVersionView>): ConfigRunBase | undefined {
  if (!isCurrentView) {
    return selected?.currentAttemptId
      ? { kind: 'candidate', candidateId: selected.candidateId, expectedAttemptId: selected.currentAttemptId, expectedCandidateToken: selected.candidateToken }
      : undefined
  }
  if (slot?.candidateId) return { kind: 'current', expectedCurrentToken: slot.currentToken }
  if (seed) return { kind: 'legacy', legacySource: configLegacySource(seed) }
  return slot?.currentToken?.trim() ? { kind: 'current', expectedCurrentToken: slot.currentToken } : undefined
}

function resolveContinuation(
  isCurrentView: boolean,
  slot: InterfaceConfigCurrent | undefined,
  serverReceipt: ConfigContinuation | null | undefined,
  recentReceipt: ConfigContinuation | undefined,
) {
  const immediateError = serverReceipt && !serverReceipt.attemptId && recentReceipt?.contentToken === serverReceipt.contentToken
    ? recentReceipt.errorMessage : undefined
  const recovered = serverReceipt ? { ...serverReceipt, errorMessage: immediateError ?? serverReceipt.errorMessage } : recentReceipt
  return isCurrentView && recovered?.candidateId === slot?.candidateId && recovered?.contentToken === slot?.currentToken ? recovered : null
}

function saveSourceIsCurrent(
  client: QueryClient,
  requirementId: string,
  view: ReturnType<typeof configVersionView>,
  source?: ConfigSaveSource,
) {
  const { isCurrentView, shownId, slot } = view
  const current = client.getQueryData<InterfaceConfigCurrent>(configCurrentKey(requirementId))
  if (isCurrentView) {
    if (shownId && slot && !isCurrentConfigSource(client, requirementId, { candidateId: shownId, contentToken: slot.currentToken })) return false
    if (!shownId && current !== slot) return false
  } else if (current?.candidateId === shownId) return false
  if (!source) return true
  const detail = readyConfigCandidate(client, requirementId, source.candidateId)
  return detail?.candidateToken === source.expectedCandidateToken && detail.currentAttemptId === source.expectedAttemptId
}

export function useConfigWorkspace({
  actorId, projectId, requirementId, open, chooseConnection, onOpenExtraction, onRecordExtraction,
}: InterfaceConfigWorkspaceProps) {
  const client = useQueryClient()
  const { can } = useProjectAccess(projectId)
  const state = useInterfaceConfig(requirementId, actorId, open)
  const { candidateId, pending, running, submit } = state
  const version = configVersionView(state)
  const { slot, isCurrentView, seed, list, shownId, selected } = version
  const [saving, setSaving] = useState(false)
  const [localError, setLocalError] = useState<string>()
  const [recentReceipt, setRecentReceipt] = useState<ConfigContinuation>()
  const saveOpen = useRef(false)
  const mounted = useRef(false)
  useEffect(() => { mounted.current = true; return () => { mounted.current = false } }, [])
  const { choosing, choiceOpen, withConnection } = useConnectionSession({ open, chooseConnection, saveOpen, mounted, setLocalError })
  const recovery = useConfigContinuation(requirementId, actorId, undefined, open && Boolean(slot?.candidateId))
  const canWrite = Boolean(slot?.capabilities?.unifiedEnabled) && can('write')
  const canGenerate = Boolean(slot?.capabilities?.unifiedEnabled && slot.capabilities.matchEnabled) && can('execute')
  const canReview = Boolean(slot?.capabilities?.unifiedEnabled) && can('review')
  const editable = !isCurrentView && selected?.editable && selected.disposition === 'available'
  const busy = Boolean(pending || choosing || saving)
  const selectionBusy = busy && !state.adoption.awaitingAdoption
  const canChange = canWrite && (isCurrentView || Boolean(selected?.disposition === 'available'))
  const canAdopt = canReview && !isCurrentView && selected?.disposition === 'available' &&
    Boolean(list?.items.length && list.items.every(item => item.availability === 'available'))
  const continuation = resolveContinuation(isCurrentView, slot, recovery.data, recentReceipt)
  const base = deriveRunBase(version)
  const viewKey = JSON.stringify([requirementId, isCurrentView, shownId,
    isCurrentView ? slot?.currentToken : selected?.candidateToken, isCurrentView ? seed?.seedToken : selected?.currentAttemptId])
  const writable = open && canChange && !running && !version.readError
  const latestView = useRef<LatestViewState>({
    requirementId, viewKey, isCurrentView, base, attempt: state.attempt, running, readError: version.readError, writable,
  })
  useLayoutEffect(() => {
    latestView.current = {
      requirementId, viewKey, isCurrentView, base, attempt: state.attempt, running, readError: version.readError, writable,
    }
  }, [requirementId, viewKey, isCurrentView, base, state.attempt, running, version.readError, writable])

  const openExtraction = (result: ConfigContinuation) => {
    const target = configExtractionTarget(result)
    if (mounted.current && target) onOpenExtraction(target)
  }
  const selectVersion = (id?: string) => {
    if (selectionBusy || saveOpen.current || choiceOpen.current) return false
    setLocalError(undefined); state.setCandidateId(id)
    return true
  }

  function generate(request: GenerateRequest = { mode: 'rematch' }) {
    if (!canGenerate || busy || running || choiceOpen.current) return
    if (request.mode === 'rematch' && ((candidateId && !isCurrentView && !base) || (isCurrentView && Boolean(version.readError)))) return
    const clicked: RunSnapshot = {
      mode: request.mode,
      retryAttemptId: request.mode === 'rematch' ? undefined : request.retryAttemptId,
      requirementId, viewKey, isCurrentView, shownId,
      currentToken: slot?.currentToken, seedToken: seed?.seedToken,
      base, invalidated: Boolean(slot?.invalidatedAt),
    }
    void withConnection(async (connectionId, signal) => {
      const resolved = await resolveRunBody(client, latestView, clicked, signal)
      if (!mounted.current || resolved.kind === 'aborted') return
      if (resolved.kind === 'error') { setLocalError(resolved.message); return }
      await submit({ kind: 'run', body: { connectionId, ...resolved.body } })
    }, { alwaysConfirm: true })
  }

  async function save({ addInterfaceIds, removeInterfaceIds }: ConfigChanges, pinned?: ConfigSaveSource, reviewedView = viewKey) {
    if (busy || saveOpen.current || choiceOpen.current || !writable) return
    if (reviewedView !== viewKey || (pinned && pinned.candidateId !== shownId)) {
      setLocalError('配置版本已变化，请复核后重试。'); return
    }
    const added = addInterfaceIds?.filter(id => !list?.interfaceIds.includes(id))
    const removed = removeInterfaceIds?.filter(id => list?.interfaceIds.includes(id))
    if (!added?.length && !removed?.length) return
    const changes = { addInterfaceIds: added, removeInterfaceIds: removed }
    saveOpen.current = true; setSaving(true); setLocalError(undefined)
    try {
      const source = pinned ?? configSaveSource(shownId && isCurrentView
        ? await client.fetchQuery({ queryKey: configDetailKey(requirementId, shownId), queryFn: () => interfaceConfigApi.detail(requirementId, shownId) })
        : selected)
      if (!mounted.current || latestView.current.viewKey !== viewKey || !latestView.current.writable ||
        !saveSourceIsCurrent(client, requirementId, version, source)) {
        setLocalError('配置版本已变化，请复核后重试。'); return
      }
      if (!shownId) return await submit({ kind: 'create', body: { ...changes, legacySource: seed ? configLegacySource(seed) : undefined } })
      if (!source) { setLocalError('无法读取版本，请刷新后重试。'); return }
      return await submit({ kind: editable ? 'edit' : 'derive', id: source.candidateId,
        body: { ...changes, expectedAttemptId: source.expectedAttemptId, expectedCandidateToken: source.expectedCandidateToken } })
    } catch (reason) { setLocalError(configErrorLabel(reason)) }
    finally { saveOpen.current = false; setSaving(false) }
  }

  async function acceptAdoption(receipt: CandidateAdoptResult) {
    const identity = { candidateId: receipt.candidateId, contentToken: receipt.contentToken }
    if (mounted.current && !receipt.continuationAttemptId && receipt.continuationError) onRecordExtraction?.(identity)
    const snapshotId = selected?.candidateId === receipt.candidateId ? selected.snapshotId : undefined
    if (snapshotId) {
      const next = { ...identity, snapshotId, errorMessage: receipt.continuationError, attemptId: receipt.continuationAttemptId ?? null }
      setRecentReceipt(next); openExtraction(next)
    } else if (receipt.continuationAttemptId || receipt.continuationError) {
      try {
        const recovered = await interfaceConfigApi.continuation(requirementId, identity)
        if (recovered) { setRecentReceipt(recovered); openExtraction(recovered) }
      } catch (reason) { setLocalError(configErrorLabel(reason)) }
    }
  }

  async function adopt(continueAfter?: boolean) {
    if (!canAdopt || !slot || !selected?.currentAttemptId || busy || running || saveOpen.current || choiceOpen.current) return
    const identity = {
      action: 'adopt' as const, candidateId: selected.candidateId, expectedCurrentToken: slot.currentToken,
      expectedCandidateToken: selected.candidateToken, expectedAttemptId: selected.currentAttemptId,
    }
    const commit = async (connectionId?: string) => {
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
    if (saveOpen.current) return
    const kind = pending?.command.kind
    if (!(kind === 'run' || kind === 'continueExtraction' ? can('execute') : kind === 'adopt' ? canReview : canWrite)) return
    const receipt = await state.replay()
    if (receipt?.kind === 'adopt') await acceptAdoption(receipt)
    if (receipt?.kind === 'continueExtraction' && mounted.current) onOpenExtraction(receipt.target)
    return receipt
  }

  return {
    state, ...version, can, canWrite, canChange, canGenerate, canReview, canAdopt,
    editable, busy, selectionBusy, continuation, recovery, localError, setLocalError, base, viewKey,
    openExtraction, selectVersion, withConnection, generate, save, adopt, retryExtraction, replay,
  }
}
