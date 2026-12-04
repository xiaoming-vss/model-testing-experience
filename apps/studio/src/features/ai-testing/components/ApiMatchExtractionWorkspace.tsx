import { Alert, Button, Skeleton } from 'antd'
import type { ComponentProps } from 'react'
import { getErrorMessage } from '@/utils/format'
import type { ExtractionTarget } from '../api/apiInterfaceMatch.api'
import type { GenerationChainStage } from '../api/generationChain.api'
import { activeExtraction, useApiMatchExtraction } from '../hooks/useApiMatchExtraction'
import { CandidateStageWorkspace } from './CandidateStageWorkspace'
import { GenerationArtifactFrame } from './GenerationArtifactFrame'

type Props = Omit<ComponentProps<typeof CandidateStageWorkspace>, 'kind' | 'stage' | 'initialCandidateId'> & {
  stage?: GenerationChainStage
  target: ExtractionTarget
}

export function ApiMatchExtractionWorkspace({ stage, target, ...props }: Props) {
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
      {pending ? <Skeleton paragraph={{ rows: 2 }} /> : <div><Button onClick={refresh}>刷新本次提取</Button></div>}
    </div>
  </GenerationArtifactFrame>
}
