import { CasePushDialog } from './CasePushDialog'
import { useCasePushTarget } from '../hooks/useCasePushTarget'
import { useCasePushWorkflow } from '../hooks/useCasePushWorkflow'

export function CasePushModal({ suiteId, suiteName, caseIds, count, projectId, onClose }: {
  suiteId: string; suiteName?: string; caseIds: string[]; count: number; projectId: string; onClose: () => void
}) {
  const target = useCasePushTarget(projectId)
  const flow = useCasePushWorkflow({
    suiteId,
    caseIds,
    values: target.values,
    setValues: target.setValues,
    projectRole: target.project?.role,
    canPreview: Boolean(target.watchedExecution && target.watchedStory),
  })
  return <CasePushDialog target={target} flow={flow} projectId={projectId} count={count} suiteName={suiteName} onClose={onClose} />
}
