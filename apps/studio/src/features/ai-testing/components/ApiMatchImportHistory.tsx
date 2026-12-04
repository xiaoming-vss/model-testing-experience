import { Alert, Button, Modal, Skeleton } from 'antd'
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { getErrorMessage } from '@/utils/format'
import { apiMatchImport } from '../api/apiMatchImport.api'
import type { ApiMatchContext } from '../api/apiInterfaceMatch.api'
import { useApiMatchImportRefs } from '../hooks/apiMatchImportHistory'
import { matchActionLabels } from '../utils/apiMatchPresentation'
import { ApiMatchCaseSourceList, ApiMatchOutputCoverage } from './ApiMatchArtifactSource'
import { MatchGaps } from './ApiMatchGaps'

export function ApiMatchImportHistory({ requirementId, candidateId, context }: {
  requirementId: string
  candidateId: string
  context: ApiMatchContext
}) {
  const entries = useApiMatchImportRefs(requirementId, candidateId)
  const [selected, setSelected] = useState<string>()
  const entry = entries.find(item => item.importId === selected)
  const read = useQuery({
    queryKey: ['apiMatchImportReceipt', requirementId, candidateId, entry?.importId],
    queryFn: ({ signal }) => apiMatchImport.receipt(requirementId, candidateId, entry!, signal),
    enabled: Boolean(entry), retry: false, refetchOnMount: 'always',
  })
  if (!entries.length) return null
  const receipt = read.isSuccess && !read.isFetching ? read.data : undefined
  const labels = matchActionLabels(context.scenarios)
  return <section aria-label="正式导入来源">
    <details><summary>查看正式导入来源</summary>
      {entries.map(item => <div key={item.importId}>
        <Button type="link" size="small" onClick={() => setSelected(item.importId)}>导入 {item.importId}</Button>
      </div>)}
    </details>
    {entry ? <Modal open title="正式导入来源" width={720} onCancel={() => setSelected(undefined)} footer={null}>
      {read.isFetching ? <Skeleton paragraph={{ rows: 2 }} /> : null}
      {read.isError ? <Alert showIcon type="warning" title={getErrorMessage(read.error)}
        action={<Button onClick={() => void read.refetch()}>重试读取</Button>} /> : null}
      {receipt ? <div className="grid max-h-[60vh] gap-3 overflow-auto [overflow-wrap:anywhere]">
        <p className="m-0">导入回执 {receipt.importId} · 正式用例 {receipt.changedCaseIds.length} 条</p>
        {receipt.apiMatchCaseSources ? <ApiMatchCaseSourceList labels={labels}
          rows={Object.entries(receipt.apiMatchCaseSources).map(([caseId, row]) => ({ ...row, caseId }))} />
          : <Alert type="info" title="此历史回执没有逐用例来源。" />}
        <MatchGaps gaps={context.coverageGaps} labels={labels} />
        <ApiMatchOutputCoverage gaps={receipt.apiMatchCoverageGaps ?? []} labels={labels} />
      </div> : null}
    </Modal> : null}
  </section>
}
