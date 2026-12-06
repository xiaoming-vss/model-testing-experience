import { Alert, Button, Skeleton } from 'antd'
import { useState, type ComponentProps } from 'react'
import { getErrorMessage } from '@/utils/format'
import { useProjectAccess } from '@/domain/projects/hooks/useProjectAccess'
import type { ExtractionTarget } from '../api/apiInterfaceMatch.api'
import type { ConfigExtractionTarget } from '../api/interfaceConfig.api'
import type { GenerationChainStage } from '../api/generationChain.api'
import { activeExtraction, useApiMatchExtraction } from '../hooks/useApiMatchExtraction'
import { useInterfaceConfig } from '../hooks/useInterfaceConfig'
import { CandidateStageWorkspace } from './CandidateStageWorkspace'
import { GenerationArtifactFrame } from './GenerationArtifactFrame'

type Props = Omit<ComponentProps<typeof CandidateStageWorkspace>, 'kind' | 'stage' | 'initialCandidateId'> & {
  stage?: GenerationChainStage
  target: ExtractionTarget | ConfigExtractionTarget
  actorId?: string
  onRetryConfig?: (target: ConfigExtractionTarget) => void
}

export function ApiMatchExtractionWorkspace({ stage, target, actorId, onRetryConfig, ...props }: Props) {
  const { attempt, candidate, exactCandidate } = useApiMatchExtraction(props.requirementId, target, stage, props.open)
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
  return <GenerationArtifactFrame open={props.open} onCancel={props.onClose} title="接口配置提取" className="generation-chain-modal">
    <div className="grid gap-3 p-4 [overflow-wrap:anywhere]">
      <Alert showIcon type={denied || failed ? 'warning' : 'info'} title={title}
        description={denied ? getErrorMessage(attempt.error ?? candidate.error) : failed ? info?.errorMessage : undefined} />
      <p className="m-0">提取尝试 {target.attemptId}</p>
      {pending ? <Skeleton paragraph={{ rows: 2 }} /> : <div className="flex flex-wrap gap-2">
        <Button onClick={refresh}>刷新本次提取</Button>
        {failed && target.confirmationId === null && onRetryConfig ? <RetryConfigExtraction
          requirementId={props.requirementId} projectId={props.projectId} actorId={actorId} target={target}
          chooseConnection={props.chooseConnection} onRetry={onRetryConfig} /> : null}
      </div>}
    </div>
  </GenerationArtifactFrame>
}

function RetryConfigExtraction({ requirementId, projectId, actorId, target, chooseConnection, onRetry }: {
  requirementId: string; projectId: string; actorId?: string; target: ConfigExtractionTarget
  chooseConnection: Props['chooseConnection']; onRetry: (target: ConfigExtractionTarget) => void
}) {
  const { can } = useProjectAccess(projectId)
  const { submit, replay, pending, error } = useInterfaceConfig(requirementId, actorId, false)
  const [choosing, setChoosing] = useState(false)
  const [choiceError, setChoiceError] = useState<string>()
  if (!can('execute')) return null
  async function retry() {
    setChoosing(true)
    setChoiceError(undefined)
    try {
      const receipt = pending?.uncertain ? await replay() : await submit({ kind: 'continueExtraction',
        body: { connectionId: (await chooseConnection()).connectionId, currentToken: target.currentToken } })
      if (receipt?.kind === 'continueExtraction') onRetry({ ...target, attemptId: receipt.attemptId })
    } catch (reason) {
      const message = getErrorMessage(reason)
      if (!['已取消操作', '已取消上一次操作', '页面已关闭'].includes(message)) setChoiceError(message)
    } finally {
      setChoosing(false)
    }
  }
  return <>
    <Button loading={choosing} disabled={Boolean(pending && (!pending.uncertain ||
      pending.command.kind !== 'continueExtraction' || pending.command.body.currentToken !== target.currentToken))}
      onClick={() => void retry()}>{pending?.uncertain ? '重试上次提取请求' : '重试提取'}</Button>
    {choiceError || error ? <Alert className="w-full" type="error" showIcon title={choiceError ?? error?.message} /> : null}
  </>
}
