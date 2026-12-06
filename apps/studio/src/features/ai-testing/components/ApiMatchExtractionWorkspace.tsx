import { Alert, Button, Skeleton } from 'antd'
import { useState, type ComponentProps, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { ApiError } from '@/shared/api/request'
import { getErrorMessage } from '@/utils/format'
import { useProjectAccess } from '@/domain/projects/hooks/useProjectAccess'
import type { ExtractionTarget } from '../api/apiInterfaceMatch.api'
import { configExtractionTarget, type ConfigContinuation, type ConfigExtractionTarget } from '../api/interfaceConfig.api'
import type { GenerationChainStage } from '../api/generationChain.api'
import { activeExtraction, useApiMatchExtraction } from '../hooks/useApiMatchExtraction'
import { useConfigContinuation, useInterfaceConfig, useInterfaceConfigCurrent } from '../hooks/useInterfaceConfig'
import { configExtractionSelection } from '../utils/configExtractionSelection'
import { ApiConfigDiagramView } from './ApiConfigDiagramView'
import { CandidateStageWorkspace } from './CandidateStageWorkspace'
import { GenerationArtifactFrame } from './GenerationArtifactFrame'
import candidateStyles from '../styles/candidate-workspace.module.css'

type ExtractionProps = Omit<ComponentProps<typeof CandidateStageWorkspace>, 'kind' | 'stage' | 'initialCandidateId'> & {
  stage?: GenerationChainStage
  actorId?: string
  onRetryConfig?: (target: ConfigExtractionTarget) => void
}
type Props = ExtractionProps & {
  target: ExtractionTarget | ConfigExtractionTarget
  readOnly?: boolean
  onShowCurrent?: () => void
  onObservedRetry?: (receipt: ConfigContinuation) => void
}

export function ApiMatchExtractionWorkspace({ stage, target, actorId, onRetryConfig, readOnly, onShowCurrent, onObservedRetry, ...props }: Props) {
  const { attempt, candidate, exactCandidate } = useApiMatchExtraction(props.requirementId, target, stage, props.open)
  if (exactCandidate && readOnly) return <ExtractionReading {...props} title="提取产物只读" pending={false} warning={false}
    version={`提取尝试 ${target.attemptId}`} artifact={exactCandidate.content}
    actions={onShowCurrent && <Button onClick={onShowCurrent}>查看当前版本的提取</Button>} />

  if (exactCandidate) return <CandidateStageWorkspace {...props}
    kind="api" initialCandidateId={exactCandidate.candidateId}
    stage={{ stage: 'interface_extract', label: stage?.label ?? '接口配置提取', order: stage?.order ?? 0,
      state: 'draft', upstreamStages: stage?.upstreamStages ?? [] }} />

  const info = attempt.data
  const denied = attempt.isError || candidate.isError
  const pending = attempt.isPending || Boolean(info?.candidateId && candidate.isPending)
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
      {failed && target.confirmationId === null && onRetryConfig ? <RetryConfigExtraction
        {...props} actorId={actorId} receipt={{ candidateId: target.configCandidateId, snapshotId: target.configSnapshotId,
          contentToken: target.currentToken, attemptId: target.attemptId, errorMessage: info?.errorMessage }}
        onObservedRetry={onObservedRetry} onRetry={onRetryConfig} /> : null}
      {onShowCurrent && <Button onClick={onShowCurrent}>查看当前版本的提取</Button>}
    </>} />
}

export function ConfigExtractionRecovery({ target, fallback, ...props }: ExtractionProps & { target?: ConfigExtractionTarget; fallback: ReactNode }) {
  const { actorId, projectId, requirementId, open, onRetryConfig } = props
  const selection = configExtractionSelection(actorId, projectId, requirementId)
  const [showCurrent, setShowCurrent] = useState(false)
  const [retryObservation, setRetryObservation] = useState<ConfigContinuation>()
  const selected = retryObservation ?? (showCurrent ? undefined : target ? {
    candidateId: target.configCandidateId, contentToken: target.currentToken,
  } : selection.read())
  const identity = selected ? { candidateId: selected.candidateId, contentToken: selected.contentToken } : undefined
  const current = useInterfaceConfigCurrent(requirementId, open)
  const permitted = Boolean(identity || current.data?.candidateId)
  const recovery = useConfigContinuation(requirementId, actorId, identity, open && permitted)
  const observedSnapshotId = retryObservation?.snapshotId ?? (!showCurrent ? target?.configSnapshotId : undefined)
  const recovered = recovery.isPending ? retryObservation : recovery.data
  const receipt = !recovery.isError && (!observedSnapshotId || recovered?.snapshotId === observedSnapshotId) ? recovered : null
  const exact = receipt ? configExtractionTarget(receipt) : !showCurrent ? target : undefined
  const matchesCurrent = !current.isError && current.data?.candidateId === exact?.configCandidateId &&
    current.data?.currentToken === exact?.currentToken
  const readOnly = Boolean(identity || !matchesCurrent)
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
  if (exact) return <ApiMatchExtractionWorkspace key={exact.attemptId} {...props} target={exact} readOnly={readOnly}
    onShowCurrent={onShowCurrent} onObservedRetry={recordRetry} />
  if (!identity && !current.isPending && !permitted) return fallback
  if (!identity && (recovery.isSuccess && !receipt || recovery.error instanceof ApiError && recovery.error.status === 404)) return fallback
  if (receipt && !receipt.attemptId && !receipt.errorCode && !receipt.errorMessage && !identity) return fallback
  const pending = current.isPending && !identity || recovery.isPending && permitted && !receipt
  const failed = Boolean(receipt && (receipt.errorMessage || receipt.errorCode))
  return <ExtractionReading {...props} pending={pending} warning={!pending}
    title={pending ? '正在定位此次配置提取' : failed ? '已采用，配置提取未启动' : '无法恢复此次配置提取'}
    description={receipt?.errorMessage ?? (recovery.error ? getErrorMessage(recovery.error) : undefined)}
    version={receipt ? `接口配置版本 ${receipt.candidateId.slice(0, 8)}` : undefined} actions={<>
      {failed && receipt && onRetryConfig ? <RetryConfigExtraction {...props} receipt={receipt}
        onObservedRetry={recordRetry} onRetry={onRetryConfig} /> : null}
      {!pending && !failed && <Button onClick={() => void recovery.refetch()}>刷新本次提取</Button>}
      {onShowCurrent && <Button onClick={onShowCurrent}>查看当前版本的提取</Button>}
    </>} />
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
      const connection = pending ? null : await chooseConnection()
      onObservedRetry?.(receipt)
      const result = canReplay ? await replay() : connection ? await submit({ kind: 'continueExtraction',
        body: { connectionId: connection.connectionId, observed: receipt } }) : undefined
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
