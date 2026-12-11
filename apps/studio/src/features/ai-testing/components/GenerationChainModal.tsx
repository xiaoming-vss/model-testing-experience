import { Alert, Button, Spin } from 'antd'
import { lazy, Suspense, type ReactNode } from 'react'
import type { GenerationChainKind } from '../api/generationChain.api'
import type { GenerationChainWorkspace } from '../hooks/useRequirementGenerationChain'
import { getErrorMessage } from '@/utils/format'
import type { ExtractionTarget } from '../api/apiInterfaceMatch.api'
import { INTERFACE_CONFIG_STAGE, type ConfigExtractionTarget } from '../api/interfaceConfig.api'
import { configExtractionSelection } from '../utils/configExtractionSelection'
import { GenerationArtifactFrame } from './GenerationArtifactFrame'
import type { CandidateRunSourceGuard } from './CandidateStageWorkspace'
import type { UiGenerationSourceOptionsState } from './UiGenerationSourceConfig'

const CandidateStageWorkspace = lazy(() => import('./CandidateStageWorkspace').then(module => ({ default: module.CandidateStageWorkspace })))
const ApiMatchExtractionWorkspace = lazy(() => import('./ApiMatchExtractionWorkspace').then(module => ({ default: module.ApiMatchExtractionWorkspace })))
const ConfigExtractionRecovery = lazy(() => import('./ApiMatchExtractionWorkspace').then(module => ({ default: module.ConfigExtractionRecovery })))
const InterfaceConfigWorkspace = lazy(() => import('./InterfaceConfigWorkspace').then(module => ({ default: module.InterfaceConfigWorkspace })))

/** Present the current stage through the candidate workflow. */
export function GenerationChainModal({ workspace, requirementId, requirementName, projectId, actorId, open, onClose, onOpenLegacy, onOpenConfig, inspectorContainer, inspectorActionContainer, uiSourceOptions, onOpenProfile, chooseGitlab, gitlabDialog, extractionTarget, extractionFailureRunId, onOpenExtraction }: {
  workspace: GenerationChainWorkspace
  requirementId: string
  requirementName: string
  projectId: string
  open: boolean
  actorId?: string
  extractionTarget?: ExtractionTarget | ConfigExtractionTarget
  extractionFailureRunId?: string
  onOpenExtraction: (target: ExtractionTarget | ConfigExtractionTarget) => void
  onOpenConfig?: () => void
  onClose: () => void
  onOpenLegacy: (kind: GenerationChainKind) => void
  inspectorContainer?: HTMLElement | null
  inspectorActionContainer?: HTMLElement | null
  uiSourceOptions?: UiGenerationSourceOptionsState
  onOpenProfile?: () => void
  chooseGitlab?: (projectId: string) => Promise<string>
  gitlabDialog?: ReactNode
}) {
  const { chain, stage, selected, detail } = workspace
  if (!selected) return null
  const selection = configExtractionSelection(actorId, projectId, requirementId)
  const openConfigExtraction = (target: ConfigExtractionTarget) => {
    selection.remember({ candidateId: target.configCandidateId, contentToken: target.currentToken })
    onOpenExtraction(target)
  }
  if (selected.kind === 'api' && selected.stage === INTERFACE_CONFIG_STAGE) {
    if (!open) return null
    return <Suspense fallback={<Spin />}><InterfaceConfigWorkspace key={requirementId}
      requirementId={requirementId} projectId={projectId} actorId={actorId} open={open} onClose={onClose}
      inspectorContainer={inspectorContainer} inspectorActionContainer={inspectorActionContainer}
      chooseConnection={workspace.personalLlm.choose} onOpenExtraction={openConfigExtraction}
      onOpenLegacyExtraction={onOpenExtraction} extractionFailureRunId={extractionFailureRunId}
      onRecordExtraction={selection.remember} /></Suspense>
  }
  const generic = (runSourceGuard?: CandidateRunSourceGuard) => stage && chain?.candidateMode
    ? <Suspense fallback={open ? <Spin /> : null}><CandidateStageWorkspace key={`${selected.kind}:${selected.stage}`} requirementId={requirementId} requirementName={requirementName}
      projectId={projectId} kind={selected.kind} stage={stage} open={open} onClose={onClose}
      inspectorContainer={inspectorContainer} inspectorActionContainer={inspectorActionContainer} runSourceGuard={runSourceGuard}
      chooseConnection={() => workspace.personalLlm.chooseRun(false, { label: '生成要求（选填）', placeholder: '补充本次生成需要关注的内容' })}
      uiSourceOptions={uiSourceOptions} onOpenProfile={onOpenProfile} chooseGitlab={chooseGitlab} gitlabDialog={gitlabDialog} /></Suspense>
    : <GenerationArtifactFrame open={open} onCancel={onClose} footer={null}
    className="generation-chain-modal" title={stage?.label ?? '阶段详情'}>
    {detail.isPending ? <div className="flex min-h-0 flex-1 items-center justify-center"><Spin /></div>
      : detail.error ? <Alert showIcon type="error" title="阶段详情读取失败" description={getErrorMessage(detail.error)}
          action={<Button onClick={() => void detail.refetch()}>重试</Button>} />
        : selected.kind === 'api'
          ? <Alert showIcon type="info" title="请先在统一接口配置中准备并采用接口清单"
              action={onOpenConfig ? <Button type="primary" onClick={onOpenConfig}>打开接口配置</Button> : undefined} />
          : <Alert showIcon type="info" title="请先完成生成设置"
              action={<Button type="primary" onClick={() => onOpenLegacy(selected.kind)}>前往设置</Button>} />}
  </GenerationArtifactFrame>
  if (!open || selected.kind !== 'api' || selected.stage !== 'interface_extract') return generic()
  const extractionProps = { stage, open, onClose, actorId, requirementId, requirementName, projectId, inspectorContainer,
    inspectorActionContainer, chooseConnection: () => workspace.personalLlm.chooseRun(false) }
  return <Suspense fallback={<Spin />}>
    {extractionTarget && extractionTarget.confirmationId !== null
      ? <ApiMatchExtractionWorkspace key={extractionTarget.attemptId} {...extractionProps} target={extractionTarget} />
      : <ConfigExtractionRecovery key={`${actorId}:${projectId}:${requirementId}:${extractionTarget?.attemptId ?? 'open'}`} {...extractionProps}
        target={extractionTarget} fallback={generic} onRetryConfig={openConfigExtraction} />}
  </Suspense>
}
