import type { ExecutionConfigResult } from './useExecutionConfig'
import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { useProjectAccess } from '@/domain/projects/hooks/useProjectAccess'
import {
  configExtractionTarget,
  configLegacySource,
  interfaceConfigApi,
  type ConfigChanges,
  type ConfigContinuation,
  type LegacySeedSummary,
} from '../api/interfaceConfig.api'
import type { CandidateAdoptResult } from '../api/generationCandidates.contract'
import {
  configDetailKey,
  configErrorLabel,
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
import {
  configSaveSource,
  configVersionView,
  deriveRunBase,
  deriveWorkspaceFlags,
  resolveContinuation,
  saveSourceIsCurrent,
  type ConfigSaveSource,
  type InterfaceConfigWorkspaceProps as BaseWorkspaceProps,
} from './configWorkspaceModel'

export { configSaveSource, type ConfigSaveSource }
export type InterfaceConfigWorkspaceProps = Omit<BaseWorkspaceProps, 'chooseConnection'> &
  Pick<Parameters<typeof useConnectionSession>[0], 'chooseConnection'>

function useLatestView(view: LatestViewState) {
  const latest = useRef(view)
  useLayoutEffect(() => { latest.current = view }, [view])
  return latest
}

const rematchOptions = {
  title: '重新匹配接口', okText: '开始匹配', showInstruction: false,
  summary: '重新捕获需求关联接口并保存为新候选，采用后替换当前清单。',
}
const adoptAndExtractOptions = {
  title: '采用并生成 · 接口配置提取', okText: '采用并开始生成', showInstruction: true,
  summary: '将采用当前候选接口清单，并立即启动接口配置提取。',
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
  const busy = Boolean(pending || choosing || saving)
  const flags = deriveWorkspaceFlags(version, state, can, busy)
  const { canWrite, canChange, canGenerate, canAdopt, legacySourceState, isAmbiguousLegacy, captureActive, editable, selectionBusy } = flags
  const continuation = resolveContinuation(isCurrentView, slot, recovery.data, recentReceipt)
  const base = deriveRunBase(version)
  const viewKey = JSON.stringify([requirementId, isCurrentView, shownId,
    isCurrentView ? slot?.currentToken : selected?.candidateToken, isCurrentView ? (seed?.seedToken ?? legacySourceState) : selected?.currentAttemptId])
  const writable = open && canChange && !running && !version.readError
  const latestView = useLatestView({
    requirementId, viewKey, isCurrentView, base, attempt: state.attempt, running: captureActive, readError: version.readError, writable,
  })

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
    if (!canGenerate || busy || captureActive || choiceOpen.current) return
    if (request.mode === 'rematch' && (
      (candidateId && !isCurrentView && !base) ||
      (isCurrentView && Boolean(version.readError)) ||
      (isCurrentView && !version.currentId && !seed && isAmbiguousLegacy)
    )) return
    const runBase = request.mode === 'legacy' ? { kind: 'legacy' as const, legacySource: request.legacySource } : base
    const clicked: RunSnapshot = {
      mode: request.mode,
      retryAttemptId: request.mode === 'retry' || request.mode === 'empty_fallback' ? request.retryAttemptId : undefined,
      requirementId, viewKey, isCurrentView, shownId,
      currentToken: slot?.currentToken,
      seedToken: request.mode === 'legacy' ? request.legacySource.expectedSeedToken : seed?.seedToken,
      ...(request.mode === 'legacy' ? { legacyPage: request.legacyPage, legacyPageSize: request.legacyPageSize } : {}),
      base: runBase, invalidated: Boolean(slot?.invalidatedAt),
    }
    void withConnection(async ({ connectionId }, signal) => {
      const resolved = await resolveRunBody(client, latestView, clicked, signal)
      if (!mounted.current || resolved.kind === 'aborted') return
      if (resolved.kind === 'error') { setLocalError(resolved.message); return }
      await submit({ kind: 'run', body: { connectionId, ...resolved.body } })
    }, rematchOptions)
  }

  async function createCandidate(body: { interfaceIds?: string[]; legacySource?: ReturnType<typeof configLegacySource> }) {
    if (busy || saveOpen.current || choiceOpen.current || !canWrite || running || version.readError) return
    saveOpen.current = true; setSaving(true); setLocalError(undefined)
    try { return await submit({ kind: 'create', body }) }
    catch (reason) { setLocalError(configErrorLabel(reason)) }
    finally { saveOpen.current = false; setSaving(false) }
  }

  function copyLegacySource(source: LegacySeedSummary) {
    try { return createCandidate({ legacySource: configLegacySource(source) }) }
    catch (reason) { setLocalError(configErrorLabel(reason)); return Promise.resolve(undefined) }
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
    const commit = async (result?: ExecutionConfigResult) => {
      setLocalError(undefined)
      const receipt = await submit({ kind: 'adopt', body: result ? {
        ...identity, continueAfter: true, connectionId: result.connectionId, instruction: result.instruction || undefined,
      } : identity })
      if (receipt?.kind === 'adopt') await acceptAdoption(receipt)
    }
    if (continueAfter) await withConnection(commit, adoptAndExtractOptions)
    else await commit()
  }

  async function retryExtraction({ connectionId, instruction }: ExecutionConfigResult) {
    if (!continuation) return
    const receipt = await submit({ kind: 'continueExtraction', body: { connectionId, instruction: instruction || undefined, observed: continuation } })
    if (receipt?.kind === 'continueExtraction' && mounted.current) onOpenExtraction(receipt.target)
  }

  async function replay() {
    if (saveOpen.current) return
    const kind = pending?.command.kind
    if (!(kind === 'run' || kind === 'continueExtraction' ? can('execute') : kind === 'adopt' ? can('review') : can('write'))) return
    const receipt = await state.replay()
    if (receipt?.kind === 'adopt') await acceptAdoption(receipt)
    if (receipt?.kind === 'continueExtraction' && mounted.current) onOpenExtraction(receipt.target)
    return receipt
  }

  return {
    state, ...version, can, ...flags, busy, continuation, recovery, localError, setLocalError, base, viewKey,
    openExtraction, selectVersion, withConnection, generate, save, copyLegacySource,
    createEmptyCandidate: () => createCandidate({ interfaceIds: [] }), adopt, retryExtraction, replay,
  }
}
