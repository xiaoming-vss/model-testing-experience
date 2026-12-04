import { Alert, Button, Spin } from 'antd'
import { lazy, Suspense, type ReactNode } from 'react'
import type { GenerationChainKind } from '../api/generationChain.api'
import type { GenerationChainWorkspace } from '../hooks/useRequirementGenerationChain'
import { getErrorMessage } from '@/utils/format'
import type { ExtractionTarget } from '../api/apiInterfaceMatch.api'
import { GenerationArtifactFrame } from './GenerationArtifactFrame'
import type { UiGenerationSourceOptionsState } from './UiGenerationSourceConfig'

const CandidateStageWorkspace = lazy(() => import('./CandidateStageWorkspace').then(module => ({ default: module.CandidateStageWorkspace })))
const ApiMatchExtractionWorkspace = lazy(() => import('./ApiMatchExtractionWorkspace').then(module => ({ default: module.ApiMatchExtractionWorkspace })))

/** Present the current stage through the candidate workflow. */
export function GenerationChainModal({ workspace, requirementId, requirementName, projectId, open, onClose, onOpenLegacy, inspectorContainer, inspectorActionContainer, uiSourceOptions, onOpenProfile, chooseGitlab, gitlabDialog, extractionTarget }: {
  workspace: GenerationChainWorkspace
  requirementId: string
  requirementName: string
  projectId: string
  open: boolean
  extractionTarget?: ExtractionTarget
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
  if (open && selected.kind === 'api' && selected.stage === 'interface_extract' && extractionTarget) {
    return <Suspense fallback={<Spin />}><ApiMatchExtractionWorkspace key={extractionTarget.attemptId} target={extractionTarget} stage={stage} open={open} onClose={onClose}
      requirementId={requirementId} requirementName={requirementName} projectId={projectId}
      inspectorContainer={inspectorContainer} inspectorActionContainer={inspectorActionContainer}
      chooseConnection={() => workspace.personalLlm.chooseRun(false)} /></Suspense>
  }
  if (stage && chain?.candidateMode) {
    return <Suspense fallback={open ? <Spin /> : null}><CandidateStageWorkspace key={`${selected.kind}:${selected.stage}`} requirementId={requirementId} requirementName={requirementName}
      projectId={projectId} kind={selected.kind} stage={stage} open={open} onClose={onClose}
      inspectorContainer={inspectorContainer} inspectorActionContainer={inspectorActionContainer}
      chooseConnection={() => workspace.personalLlm.chooseRun(false, { label: '生成要求（选填）', placeholder: '补充本次生成需要关注的内容' })}
      uiSourceOptions={uiSourceOptions} onOpenProfile={onOpenProfile} chooseGitlab={chooseGitlab} gitlabDialog={gitlabDialog} /></Suspense>
  }
  return <GenerationArtifactFrame open={open} onCancel={onClose} footer={null}
    className="generation-chain-modal" title={stage?.label ?? '阶段详情'}>
    {detail.isPending ? <div className="flex min-h-0 flex-1 items-center justify-center"><Spin /></div>
      : detail.error ? <Alert showIcon type="error" title="阶段详情读取失败" description={getErrorMessage(detail.error)}
          action={<Button onClick={() => void detail.refetch()}>重试</Button>} />
        : <Alert showIcon type="info" title="请先完成生成设置"
            action={<Button type="primary" onClick={() => onOpenLegacy(selected.kind)}>前往设置</Button>} />}
  </GenerationArtifactFrame>
}
