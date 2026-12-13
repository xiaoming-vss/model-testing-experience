import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import { TestThemeProvider } from '@/test/TestThemeProvider'
import type { ApiMatchContext } from '../api/apiInterfaceMatch.api'
import type { CurrentImportRecord } from '../api/generationCandidates.contract'
import { rememberApiMatchImportRefs } from '../hooks/apiMatchImportHistory'
import { ApiMatchImportHistory } from './ApiMatchImportHistory'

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
const context: ApiMatchContext = {
  confirmationId: 'confirmation-1',
  scenarioIds: ['sc-create', 'sc-cancel'],
  excludedScenarioIds: [],
  scenarios: [
    { scenarioId: 'sc-create', title: '创建待支付订单', dependencies: [], unresolved: [], actions: [
      { actionId: 'create', order: 1, verb: '创建', object: '订单', required: true, sourceBlockIds: [], preconditions: [] },
    ] },
    { scenarioId: 'sc-cancel', title: '取消待支付订单', dependencies: [], unresolved: [], actions: [
      { actionId: 'cancel', order: 1, verb: '取消', object: '订单', required: true, sourceBlockIds: [], preconditions: [] },
    ] },
  ],
  coverageGaps: [{ code: 'cross_request_data', scenarioId: 'sc-cancel', actionId: 'cancel', detail: '创建结果的订单 ID 需传入取消请求' }],
  evidence: [],
}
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
  rememberApiMatchImportRefs(client, 'req', [returned])
  rememberApiMatchImportRefs(client, 'req', [returned])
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
  rememberApiMatchImportRefs(client, 'req', [returned])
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

it('冷重开可按目标的生效回执读取原来源', async () => {
  const fetcher = vi.fn(async (url: string) => Response.json({
    code: 0, data: url.endsWith('/imports/import-1') ? returned : { candidateId: 'result-1', apiMatchContext: context },
  }))
  vi.stubGlobal('fetch', fetcher)
  const user = userEvent.setup()
  render(<TestThemeProvider><QueryClientProvider client={client}>
    <ApiMatchImportHistory requirementId="req" candidateId="result-2" context={context}
      targets={[{ value: 'collection-1', label: '订单接口用例', effectiveImportId: 'import-1' }]} />
  </QueryClientProvider></TestThemeProvider>)
  await user.click(await screen.findByText('查看正式导入来源'))
  await user.click(await screen.findByRole('button', { name: /订单接口用例/ }))
  expect(await screen.findByText('case-9')).toBeInTheDocument()
  expect(await screen.findAllByText(/创建待支付订单 · 1. 创建订单/)).not.toHaveLength(0)
  expect(fetcher).toHaveBeenCalledWith('/v1/requirements/req/generation/api/stages/generate/candidates/result-1', expect.anything())
  expect(fetcher).toHaveBeenCalledWith('/v1/requirements/req/generation/api/stages/generate/imports/import-1', expect.anything())
})

it('凭历史回执 ID 查原候选并在会话内保留入口', async () => {
  vi.stubGlobal('fetch', vi.fn(async (url: string) => Response.json({
    code: 0, data: url.endsWith('/imports/import-1') ? returned : { candidateId: 'result-1', apiMatchContext: context },
  })))
  const first = render(<TestThemeProvider><QueryClientProvider client={client}>
    <ApiMatchImportHistory requirementId="req" candidateId="adopted-later" />
  </QueryClientProvider></TestThemeProvider>)
  const user = userEvent.setup()
  await user.click(screen.getByText('查看正式导入来源'))
  const lookup = screen.getByRole('textbox', { name: '导入回执 ID' })
  await user.type(lookup, 'import-1{Enter}')
  expect(await screen.findByText('result-1')).toBeInTheDocument()
  expect(await screen.findAllByText(/取消待支付订单 · 1. 取消订单/)).not.toHaveLength(0)
  await screen.findByText('case-1')
  await user.keyboard('{Escape}')
  await waitFor(() => expect(lookup).toHaveFocus())
  first.unmount()
  mount()
  await user.click(screen.getByText('查看正式导入来源'))
  expect(await screen.findByRole('button', { name: '导入 import-1' })).toBeInTheDocument()
})
