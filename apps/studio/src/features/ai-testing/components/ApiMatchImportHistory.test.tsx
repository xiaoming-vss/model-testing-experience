import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import { TestThemeProvider } from '@/test/TestThemeProvider'
import type { CurrentImportRecord } from '../api/generationCandidates.contract'
import { storeApiMatchImportRefs } from '../hooks/apiMatchImportHistory'
import { ApiMatchImportHistory } from './ApiMatchImportHistory'
import { matchRun } from './apiInterfaceMatch.fixture'

const returned: CurrentImportRecord = {
  importId: 'import-1', targetType: 'api_collection', targetId: 'collection-1',
  changedCaseIds: ['case-9', 'case-1'], targetCaseCount: 7, sourceCandidateId: 'result-1',
  apiMatchCaseSources: {
    'case-1': { caseOrderNo: 2, designCaseId: 'design-2', interfaceKey: 'if_2', interfaceId: 'interface-2',
      recordVersion: 1, actionIds: ['cancel'], constraintIds: [] },
    'case-9': { caseOrderNo: 1, designCaseId: 'design-1', interfaceKey: 'if_1', interfaceId: 'interface-1',
      recordVersion: 1, actionIds: ['create'], constraintIds: [] },
  },
  apiMatchCoverageGaps: [{ code: 'constraint_not_covered', interfaceKey: 'if_1', actionId: 'create', constraintId: 'requires-ready' }],
}
const candidate = matchRun()
const context = { confirmationId: 'confirmation-1', scenarios: candidate.scenarios, coverageGaps: candidate.coverageGaps,
  scenarioIds: ['sc-create', 'sc-cancel'], excludedScenarioIds: [], evidence: candidate.evidence }
const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
function mount() {
  return render(<TestThemeProvider><QueryClientProvider client={client}>
    <ApiMatchImportHistory requirementId="req" candidateId="result-1" context={context} />
  </QueryClientProvider></TestThemeProvider>)
}
afterEach(() => {
  cleanup()
  client.clear()
  vi.unstubAllGlobals()
})

it('重放导入回执保持同一入口，重新打开按实际 caseId 和顺序读取端点', async () => {
  storeApiMatchImportRefs(client, 'req', 'result-1', [returned])
  storeApiMatchImportRefs(client, 'req', 'result-1', [returned])
  const fetcher = vi.fn(async () => Response.json({ code: 0, message: 'OK', data: returned }))
  vi.stubGlobal('fetch', fetcher)
  const first = mount()
  first.unmount()
  mount()
  const user = userEvent.setup()
  await user.click(screen.getByText('查看正式导入来源'))
  expect(screen.getAllByRole('button', { name: '导入 import-1' })).toHaveLength(1)
  await user.click(screen.getByRole('button', { name: '导入 import-1' }))
  const firstCase = (await screen.findByText('case-9')).closest('li')!
  const secondCase = (await screen.findByText('case-1')).closest('li')!
  expect(firstCase).toHaveTextContent('interface-1')
  expect(firstCase).toHaveTextContent('1. 创建订单')
  expect(secondCase).toHaveTextContent('interface-2')
  expect(firstCase.compareDocumentPosition(secondCase) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  expect(fetcher).toHaveBeenCalledWith('/v1/requirements/req/generation/api/stages/generate/imports/import-1', expect.anything())
})

it.each([403, 404, 200])('无权限、跨需求或实际 caseId 不匹配时不展示缓存来源 %s', async status => {
  storeApiMatchImportRefs(client, 'req', 'result-1', [returned])
  vi.stubGlobal('fetch', vi.fn(async () => Response.json({
    code: status === 200 ? 0 : status, message: '读取失败',
    data: { ...returned, changedCaseIds: ['unrelated-id'] },
  }, { status })))
  mount()
  const user = userEvent.setup()
  await user.click(screen.getByText('查看正式导入来源'))
  await user.click(screen.getByRole('button', { name: '导入 import-1' }))
  await screen.findByRole('button', { name: '重试读取' })
  expect(screen.queryByText('case-9')).not.toBeInTheDocument()
  expect(screen.queryByText('unrelated-id')).not.toBeInTheDocument()
})
