import { canNavigateAway } from '@/shared/utils/unsavedChanges'
import { Alert, Button, Spin } from 'antd'
import { lazy, Suspense, type ReactNode } from 'react'
import type { GenerationChainWorkspace } from '../hooks/useRequirementGenerationChain'
import { getErrorMessage } from '@/utils/format'
import type { ConfigExtractionTarget } from '../api/interfaceConfig.api'
import { configExtractionSelection } from '../utils/configExtractionSelection'
import { GenerationArtifactFrame } from './GenerationArtifactFrame'
import type { CandidateRunSourceGuard } from './CandidateStageWorkspace'
import type { UiGenerationSourceOptionsState } from './UiGenerationSourceConfig'

const CandidateStageWorkspace = lazy(() => import('./CandidateStageWorkspace').then(module => ({ default: module.CandidateStageWorkspace })))
const ConfigExtractionRecovery = lazy(() => import('./ApiMatchExtractionWorkspace').then(module => ({ default: module.ConfigExtractionRecovery })))

/** Present the current stage through the candidate workflow. */
export function GenerationChainModal({ workspace, requirementId, requirementName, projectId, actorId, open, onClose, onOpenUiSource, onOpenConfig, inspectorContainer, inspectorActionContainer, uiSourceOptions, onOpenProfile, chooseGitlab, gitlabDialog, extractionTarget, onOpenExtraction }: {
  workspace: GenerationChainWorkspace
  requirementId: string
  requirementName: string
  projectId: string
  open: boolean
  actorId?: string
  extractionTarget?: ConfigExtractionTarget
  onOpenExtraction: (target: ConfigExtractionTarget) => void
  onOpenConfig?: () => void
  onClose: () => void
  onOpenUiSource: () => void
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
  const generic = (runSourceGuard?: CandidateRunSourceGuard) => stage && chain?.candidateMode
    ? <Suspense fallback={open ? <Spin /> : null}><CandidateStageWorkspace key={`${selected.kind}:${selected.stage}`} requirementId={requirementId} requirementName={requirementName}
      perfTarget={selected.perfTarget} openPerf={target=>{if(canNavigateAway())workspace.openStage('perf',target.stage,target)}}
      projectId={projectId} kind={selected.kind} stage={stage} open={open} onClose={onClose}
      inspectorContainer={inspectorContainer} inspectorActionContainer={inspectorActionContainer} runSourceGuard={runSourceGuard}
      chooseConnection={() => workspace.runPrompt.prompt({ title: `生成新版本 · ${stage?.label ?? '阶段'}`, okText: '开始生成', showInstruction: true })}
      uiSourceOptions={uiSourceOptions} onOpenProfile={onOpenProfile} chooseGitlab={chooseGitlab} gitlabDialog={gitlabDialog} /></Suspense>
    : <GenerationArtifactFrame open={open} onCancel={onClose} footer={null}
    className="generation-chain-modal" title={stage?.label ?? '阶段详情'}>
    {detail.isPending ? <div className="flex min-h-0 flex-1 items-center justify-center"><Spin /></div>
      : detail.error ? <Alert showIcon type="error" title="阶段详情读取失败" description={getErrorMessage(detail.error)}
          action={<Button onClick={() => void detail.refetch()}>重试</Button>} />
        : selected.kind === 'api'
          ? <Alert showIcon type="info" title="请先在统一接口配置中准备并采用接口清单"
              action={onOpenConfig ? <Button type="primary" onClick={onOpenConfig}>打开接口配置</Button> : undefined} />
          : selected.kind === 'ui'
            ? <Alert showIcon type="info" title="请先查看 UI 生成来源"
                action={<Button type="primary" onClick={onOpenUiSource}>查看生成来源</Button>} />
            : <Alert showIcon type="info" title="当前阶段暂不可用"
                action={<Button onClick={onClose}>返回生成全景</Button>} />}
  </GenerationArtifactFrame>
  if (!open || selected.kind !== 'api' || selected.stage !== 'interface_extract') return generic()
  const extractionProps = { stage, open, onClose, actorId, requirementId, requirementName, projectId, inspectorContainer,
    inspectorActionContainer, chooseConnection: workspace.runPrompt.prompt }
  return <Suspense fallback={<Spin />}>
    <ConfigExtractionRecovery key={`${actorId}:${projectId}:${requirementId}:${extractionTarget?.attemptId ?? 'open'}`} {...extractionProps}
      target={extractionTarget} fallback={generic} onRetryConfig={openConfigExtraction} />
  </Suspense>
}
