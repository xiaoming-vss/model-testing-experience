import { useNavigate, useParams } from 'react-router-dom'
import { useUiCaseSuite } from './useUiCaseSuite'
import { useUiCaseOrder } from './useUiCaseOrder'
import { useUiCaseDraft } from './useUiCaseDraft'
import { useUiCaseSteps } from './useUiCaseSteps'
import { useUiCasePersistence } from './useUiCasePersistence'
import { useUiCaseRuns } from './useUiCaseRuns'
import { useUiCaseFlow } from './useUiCaseFlow'

export function useUiTestSuiteCasePage() {
  const navigate = useNavigate()
  const { suiteId = '' } = useParams<{ suiteId: string }>()
  const suite = useUiCaseSuite(suiteId)
  const order = useUiCaseOrder(suite)
  const draft = useUiCaseDraft(suite, order)
  const steps = useUiCaseSteps(draft, suite.can('write'))
  const persistence = useUiCasePersistence(suite, order, draft)
  const runs = useUiCaseRuns(suite, draft)
  const flow = useUiCaseFlow(suite, order, draft, persistence, runs)

  return { navigate, ...suite, ...order, ...draft, ...steps, ...persistence, ...runs, ...flow }
}

export type UiTestSuiteCasePageModel = ReturnType<typeof useUiTestSuiteCasePage>
