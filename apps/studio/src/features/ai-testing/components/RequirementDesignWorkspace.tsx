import { ARTIFACT_MODAL_WIDTH } from './artifactModalLayout'
import { useState, type ReactNode } from 'react'
import { Modal } from 'antd'
import { RequirementCodeRiskPanel } from './RequirementCodeRiskPanel'
import { RequirementGenerationPanorama, type RequirementReadingNode } from './RequirementGenerationPanorama'
import { useRequirementCodeRiskWorkspace } from '../hooks/useRequirementCodeRiskWorkspace'
import '@/shared/styles/list-table.css'
import taskStyles from '../styles/ai-task-detail.module.css'

/** 需求详情正文：生成全景是唯一入口，文档和代码风险从泳道入口打开。 */
export function RequirementDesignWorkspace({ actorId, requirementId, requirementName, projectId, canWrite, onOpenDocument, documentPreview, onReadingNodeChange, headerActionHost, inspectorHost }: {
  requirementId: string; requirementName: string
  actorId?: string
  projectId: string
  canWrite: boolean
  documentPreview?: ReactNode
  onOpenDocument?: () => void
  onReadingNodeChange?: (node: RequirementReadingNode | null) => void
  headerActionHost?: HTMLElement | null
  inspectorHost?: HTMLElement | null
}) {
  const [riskOpen, setRiskOpen] = useState(false)
  const codeRisk = useRequirementCodeRiskWorkspace(requirementId, projectId, riskOpen)
  const openPanoramaTab = (next: 'content' | 'codeRisk') => {
    if (next === 'content') { onOpenDocument?.(); return }
    if (next === 'codeRisk') { setRiskOpen(true); return }
  }
  return <div className="ai-requirement-design tp-surface tp-list-surface flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden text-[var(--srf-text)] [&_.ant-empty]:px-4 [&_.ant-empty]:py-8">
    <div className="ai-requirement-design-panel ai-requirement-generation-panel flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
      <RequirementGenerationPanorama actorId={actorId} requirementId={requirementId} requirementName={requirementName} projectId={projectId} canWrite={canWrite} onOpenTab={openPanoramaTab} documentPreview={documentPreview} onReadingNodeChange={onReadingNodeChange} headerActionHost={headerActionHost} inspectorHost={inspectorHost} />
    </div>
    <Modal open={riskOpen} onCancel={() => setRiskOpen(false)} footer={null} width={ARTIFACT_MODAL_WIDTH} centered destroyOnHidden
      rootClassName={taskStyles.scope}
      className="requirement-code-risk-dialog" title="代码风险分析">
      <RequirementCodeRiskPanel workspace={codeRisk} canWrite={canWrite} />
    </Modal>
  </div>
}
