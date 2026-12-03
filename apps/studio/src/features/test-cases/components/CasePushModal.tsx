import { CasePushDialog } from './CasePushDialog'
import { useCasePushTarget } from '../hooks/useCasePushTarget'
import { useCasePushWorkflow } from '../hooks/useCasePushWorkflow'

export function CasePushModal({ suiteId, suiteName, caseIds, count, projectId, onClose }: {
  suiteId?: string; suiteName?: string; caseIds: string[]; count: number; projectId: string; onClose: () => void
}) {
  const target = useCasePushTarget(projectId)
  const flow = useCasePushWorkflow({
    projectId,
    suiteId,
    caseIds,
    values: target.values,
    setValues: target.setValues,
    projectRole: target.project?.role,
    canPreview: Boolean(target.watchedExecution && target.watchedStory) && Boolean(suiteId || caseIds.length),
  })
  const sourceLabel = suiteId ? `测试集「${suiteName || '当前测试集'}」` : '全部用例（跨测试集）'
  return <CasePushDialog target={target} flow={flow} projectId={projectId} count={count} sourceLabel={sourceLabel} onClose={onClose} />
}
