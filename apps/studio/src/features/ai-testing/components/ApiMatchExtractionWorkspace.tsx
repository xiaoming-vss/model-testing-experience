import { Alert, Button, Skeleton } from 'antd'
import { useEffect, useState, type ComponentProps, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { useQueryClient } from '@tanstack/react-query'
import { ApiError } from '@/shared/api/request'
import { usePaneActive } from '@/shared/ui/paneActivity'
import { getErrorMessage } from '@/utils/format'
import { useProjectAccess } from '@/domain/projects/hooks/useProjectAccess'
import { configErrorData, configExtractionTarget, interfaceConfigCurrentSource, type ConfigContinuation, type ConfigExtractionTarget } from '../api/interfaceConfig.api'
import type { GenerationChainStage } from '../api/generationChain.api'
import { activeExtraction, useApiMatchExtraction } from '../hooks/useApiMatchExtraction'
import { refreshCurrentConfigExtraction, useConfigContinuation, useInterfaceConfig, useInterfaceConfigCurrent } from '../hooks/useInterfaceConfig'
import { configExtractionSelection } from '../utils/configExtractionSelection'
import { retryExtractionOptions } from '../hooks/useConfigConnectionSession'
import type { useStageRunPrompt } from './StageRunModal'
import { ApiConfigDiagramView } from './ApiConfigDiagramView'
import { CandidateStageWorkspace, type CandidateRunSourceGuard } from './CandidateStageWorkspace'
import { GenerationArtifactFrame } from './GenerationArtifactFrame'
import candidateStyles from '../styles/candidate-workspace.module.css'

type ExtractionProps = Omit<ComponentProps<typeof CandidateStageWorkspace>, 'kind' | 'stage' | 'initialCandidateId'> & {
  chooseConnection: ReturnType<typeof useStageRunPrompt>['prompt']
  stage?: GenerationChainStage
  actorId?: string
  onRetryConfig?: (target: ConfigExtractionTarget) => void
}
type Props = ExtractionProps & {
  target: ConfigExtractionTarget
  readOnly?: boolean
  onShowCurrent?: () => void
  onObservedRetry?: (receipt: ConfigContinuation) => void
}

export function ApiMatchExtractionWorkspace({ stage, target, actorId, onRetryConfig, readOnly, onShowCurrent, onObservedRetry, chooseConnection, ...props }: Props) {
  const { attempt, candidate, exactCandidate } = useApiMatchExtraction(props.requirementId, target, props.open)
  const info = attempt.data
  const denied = attempt.isError || candidate.isError
  const pending = attempt.isPending || Boolean(info?.candidateId && candidate.isPending)
  const [liveCandidate, setLiveCandidate] = useState(exactCandidate)
  if (exactCandidate && exactCandidate !== liveCandidate) setLiveCandidate(exactCandidate)
  else if (!pending && !exactCandidate && liveCandidate) setLiveCandidate(undefined)
  const displayed = readOnly ? exactCandidate : exactCandidate ?? (pending ? liveCandidate : undefined)
  if (displayed && readOnly) return <ExtractionReading {...props} title="提取产物只读" pending={false} warning={false}
    version={`提取尝试 ${target.attemptId}`} artifact={displayed.content}
    actions={onShowCurrent && <Button onClick={onShowCurrent}>查看当前版本的提取</Button>} />

  if (displayed) return <CandidateStageWorkspace {...props}
    kind="api" initialCandidateId={displayed.candidateId}
    stage={{ stage: 'interface_extract', label: stage?.label ?? '接口配置提取', order: stage?.order ?? 0,
      state: 'draft', upstreamStages: stage?.upstreamStages ?? [] }} />

  const running = !denied && activeExtraction(info?.status)
  const failed = !denied && ['failed', 'canceled', 'error'].includes(info?.status ?? '')
  const title = denied ? '无法读取此次配置提取' : pending ? '正在定位此次配置提取'
    : running ? (info?.status === 'pending' ? '本次配置提取正在排队' : '本次配置提取正在运行')
      : failed ? '本次配置提取未完成' : '此次提取的候选暂不可用'
  const refresh = () => {
    if (candidate.isError || info?.candidateId) void candidate.refetch()
    void attempt.refetch()
  }
  return <ExtractionReading {...props} title={title} pending={pending} warning={denied || failed}
    description={denied ? getErrorMessage(attempt.error ?? candidate.error) : failed ? info?.errorMessage : undefined}
    version={`提取尝试 ${target.attemptId}`} actions={<>
      {!pending && <Button onClick={refresh}>刷新本次提取</Button>}
      {failed && onRetryConfig ? <RetryConfigExtraction
        {...props} chooseConnection={chooseConnection} actorId={actorId} receipt={{ candidateId: target.configCandidateId, snapshotId: target.configSnapshotId,
          contentToken: target.currentToken, attemptId: target.attemptId, errorMessage: info?.errorMessage }}
        onObservedRetry={onObservedRetry} onRetry={onRetryConfig} /> : null}
      {onShowCurrent && <Button onClick={onShowCurrent}>查看当前版本的提取</Button>}
    </>} />
}

export function ConfigExtractionRecovery({ target, fallback, ...props }: ExtractionProps & {
  target?: ConfigExtractionTarget; fallback: (guard?: CandidateRunSourceGuard) => ReactNode
}) {
  const { actorId, projectId, requirementId, open, onRetryConfig } = props
  const client = useQueryClient()
  const active = usePaneActive()
  const selection = configExtractionSelection(actorId, projectId, requirementId)
  const [showCurrent, setShowCurrent] = useState(false)
  const [retryObservation, setRetryObservation] = useState<ConfigContinuation>()
  const [runConflict, setRunConflict] = useState(false)
  const selected = retryObservation ?? (showCurrent ? undefined : target ? {
    candidateId: target.configCandidateId, contentToken: target.currentToken,
  } : selection.read())
  const identity = selected ? { candidateId: selected.candidateId, contentToken: selected.contentToken } : undefined
  const pinned = Boolean(identity)
  const current = useInterfaceConfigCurrent(requirementId, open)
  const currentIdentity = current.data?.candidateId && current.data.currentToken
    ? { candidateId: current.data.candidateId, contentToken: current.data.currentToken } : undefined
  const permitted = Boolean(identity || currentIdentity)
  const recovery = useConfigContinuation(requirementId, actorId, identity ?? currentIdentity, open && permitted)
  useEffect(() => {
    if (!open || !active || pinned) return
    const refresh = () => { if (!document.hidden) void refreshCurrentConfigExtraction(client, requirementId) }
    window.addEventListener('focus', refresh)
    return () => window.removeEventListener('focus', refresh)
  }, [active, client, open, pinned, requirementId])
  const observedSnapshotId = retryObservation?.snapshotId ?? (!showCurrent ? target?.configSnapshotId : undefined)
  const recovered = recovery.isPending ? retryObservation : recovery.data
  const receipt = !recovery.isError && (!observedSnapshotId || recovered?.snapshotId === observedSnapshotId) ? recovered : null
  const exact = receipt ? configExtractionTarget(receipt) : !showCurrent ? target : undefined
  const [liveExact, setLiveExact] = useState<ConfigExtractionTarget>()
  const exactChanged = Boolean(exact && (exact.attemptId !== liveExact?.attemptId || exact.currentToken !== liveExact?.currentToken || exact.configSnapshotId !== liveExact?.configSnapshotId))
  if (exact && !pinned && exactChanged) setLiveExact(exact)
  else if ((pinned || !recovery.isPending) && !exact && liveExact) setLiveExact(undefined)
  const activeExact = exact ?? (!pinned && recovery.isPending ? liveExact : undefined)
  const runSourceGuard = !pinned && current.isSuccess && currentIdentity ? {
    source: interfaceConfigCurrentSource(currentIdentity.contentToken),
    onStart: () => setRunConflict(false),
    onError: (error: unknown) => {
      if (['concurrent_change', 'pending_upstream', 'source_stale'].includes(configErrorData(error)?.reason ?? '')) {
        setRunConflict(true)
        void refreshCurrentConfigExtraction(client, requirementId)
      }
      throw error
    },
  } : undefined
  const readOnly = !runSourceGuard
  const onShowCurrent = readOnly && (identity || exact) ? () => {
    selection.clear()
    void current.refetch()
    setRetryObservation(undefined)
    setShowCurrent(true)
  } : undefined
  function recordRetry(observed: ConfigContinuation) {
    selection.remember(observed)
    setRetryObservation(observed)
  }
  const currentNotice = open && !pinned && currentIdentity ? <Alert className="mb-3" type={runConflict ? 'warning' : 'info'}
    title={`当前采用的接口配置 ${currentIdentity.candidateId.slice(0, 8)}`}
    description={runConflict ? '上次生成使用的接口配置已变化，请核对当前版本后重新开始生成。' : undefined} /> : null
  const withCurrentNotice = (content: ReactNode) => <>
    {open && props.inspectorContainer && currentNotice ? createPortal(currentNotice, props.inspectorContainer) : currentNotice}
    {content}
  </>
  if (activeExact) return withCurrentNotice(<ApiMatchExtractionWorkspace key={pinned ? activeExact.attemptId : 'current'} {...props} target={activeExact} readOnly={readOnly}
    runSourceGuard={runSourceGuard} onShowCurrent={onShowCurrent} onObservedRetry={recordRetry} />)
  if (!identity && !permitted && (current.isSuccess || current.error instanceof ApiError && current.error.status === 404)) return fallback()
  if (runSourceGuard && (recovery.isSuccess && !receipt || recovery.error instanceof ApiError && recovery.error.status === 404 ||
      receipt && !receipt.attemptId && !receipt.errorCode && !receipt.errorMessage)) return withCurrentNotice(fallback(runSourceGuard))
  const pending = current.isPending && !identity || recovery.isPending && permitted && !receipt
  const failed = Boolean(receipt && (receipt.errorMessage || receipt.errorCode))
  const currentReadFailed = !identity && current.isError
  return withCurrentNotice(<ExtractionReading {...props} pending={pending} warning={!pending}
    title={pending ? '正在定位此次配置提取' : failed ? '已采用，配置提取未启动' : '无法恢复此次配置提取'}
    description={receipt?.errorMessage ?? (currentReadFailed ? getErrorMessage(current.error) : recovery.error ? getErrorMessage(recovery.error) : undefined)}
    version={receipt ? `接口配置版本 ${receipt.candidateId.slice(0, 8)}` : undefined} actions={<>
      {failed && receipt && onRetryConfig ? <RetryConfigExtraction {...props} receipt={receipt}
        onObservedRetry={recordRetry} onRetry={onRetryConfig} /> : null}
      {!pending && !failed && <Button onClick={() => void (currentReadFailed ? current.refetch() : recovery.refetch())}>刷新本次提取</Button>}
      {onShowCurrent && <Button onClick={onShowCurrent}>查看当前版本的提取</Button>}
    </>} />)
}

function ExtractionReading({ open, onClose, inspectorContainer, inspectorActionContainer, title, description, pending, warning, version, artifact, actions }:
  Pick<Props, 'open' | 'onClose' | 'inspectorContainer' | 'inspectorActionContainer'> & {
    title: string; description?: string; pending: boolean; warning: boolean; version?: string; artifact?: string; actions: ReactNode
  }) {
  const status = <p className="m-0 [overflow-wrap:anywhere]">{version}</p>
  const controls = <div className="flex flex-wrap gap-2 p-4">{actions}</div>
  return <>
    <GenerationArtifactFrame open={open} hideHeader={Boolean(inspectorContainer)} onCancel={onClose} title="接口配置提取" className="generation-chain-modal">
      <div className="grid gap-3 p-4 [overflow-wrap:anywhere]">
        {artifact === undefined ? <Alert showIcon type={warning ? 'warning' : 'info'} title={title} description={description} />
          : <ApiConfigDiagramView content={artifact} />}
        {!inspectorContainer && version && status}
        {pending && <Skeleton paragraph={{ rows: 2 }} />}
      </div>
      {!inspectorActionContainer && !pending && controls}
    </GenerationArtifactFrame>
    {open && inspectorContainer && createPortal(<section aria-label="提取状态" className={candidateStyles.scope}>
      <div className="gc-candidate-focus"><strong>{artifact === undefined ? '提取记录' : title}</strong>{version && status}</div>
    </section>, inspectorContainer)}
    {open && inspectorActionContainer && !pending && createPortal(controls, inspectorActionContainer)}
  </>
}

function RetryConfigExtraction({ requirementId, projectId, actorId, receipt, chooseConnection, onObservedRetry, onRetry }: {
  requirementId: string; projectId: string; actorId?: string; receipt: ConfigContinuation
  onObservedRetry?: (receipt: ConfigContinuation) => void
  chooseConnection: Props['chooseConnection']; onRetry: (target: ConfigExtractionTarget) => void
}) {
  const { can } = useProjectAccess(projectId)
  const { data: current, isError } = useInterfaceConfigCurrent(requirementId)
  const { submit, replay, pending, error } = useInterfaceConfig(requirementId, actorId, false)
  const [choosing, setChoosing] = useState(false)
  const [choiceError, setChoiceError] = useState<string>()
  if (!can('execute') || isError || current?.candidateId !== receipt.candidateId || current.currentToken !== receipt.contentToken) return null
  const saved = pending?.command.kind === 'continueExtraction' ? pending.command.body.observed : undefined
  const canReplay = pending?.uncertain && saved?.candidateId === receipt.candidateId &&
    saved.contentToken === receipt.contentToken && saved.snapshotId === receipt.snapshotId
  async function retry() {
    setChoosing(true)
    setChoiceError(undefined)
    try {
      const connection = pending ? null : await chooseConnection(retryExtractionOptions)
      onObservedRetry?.(receipt)
      const result = canReplay ? await replay() : connection ? await submit({ kind: 'continueExtraction',
        body: { connectionId: connection.connectionId, instruction: connection.instruction || undefined, observed: receipt } }) : undefined
      if (result?.kind === 'continueExtraction') onRetry(result.target)
    } catch (reason) {
      const message = getErrorMessage(reason)
      if (!['已取消操作', '已取消上一次操作', '页面已关闭'].includes(message)) setChoiceError(message)
    } finally {
      setChoosing(false)
    }
  }
  return <>
    <Button loading={choosing} disabled={Boolean(pending && !canReplay)}
      onClick={() => void retry()}>{canReplay ? '重试上次提取请求' : '重试提取'}</Button>
    {choiceError || error ? <Alert className="w-full" type="error" showIcon title={choiceError ?? error?.message} /> : null}
  </>
}
