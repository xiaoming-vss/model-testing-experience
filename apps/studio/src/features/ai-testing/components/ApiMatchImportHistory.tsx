import { Alert, Button, Input, Modal, Skeleton } from 'antd'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { getErrorMessage } from '@/utils/format'
import { apiMatchImport, type ApiMatchImportReference } from '../api/apiMatchImport.api'
import { generationCandidatesApi } from '../api/generationCandidates.api'
import type { ApiMatchContext } from '../api/apiInterfaceMatch.api'
import { rememberApiMatchImportRefs, useApiMatchImportRefs } from '../hooks/apiMatchImportHistory'
import { matchActionLabels } from '../utils/apiMatchPresentation'
import { ApiMatchCaseSourceList, ApiMatchOutputCoverage } from './ApiMatchArtifactSource'
import { MatchGaps } from './ApiMatchGaps'
import { matchActionsClass } from './apiMatchLayout'

type ImportTarget = { value: string; label: string; effectiveImportId?: string | null }

export function ApiMatchImportHistory({ requirementId, candidateId, context, targets = [] }: {
  requirementId: string
  candidateId?: string
  context?: ApiMatchContext
  targets?: ImportTarget[]
}) {
  const client = useQueryClient()
  const recent = useApiMatchImportRefs(requirementId)
  const [typedId, setTypedId] = useState('')
  const [entry, setEntry] = useState<ApiMatchImportReference>()
  const effective = targets.flatMap(item => item.effectiveImportId && item.value
    ? [{ importId: item.effectiveImportId, targetId: item.value, label: item.label }] : [])
  const read = useQuery({
    queryKey: ['apiMatchImportReceipt', requirementId, entry?.importId, entry?.targetId, entry?.sourceCandidateId],
    queryFn: ({ signal }) => apiMatchImport.receipt(requirementId, entry!, signal),
    enabled: Boolean(entry), retry: false, refetchOnMount: 'always',
  })
  const receipt = read.isSuccess && !read.isFetching ? read.data : undefined
  useEffect(() => {
    if (receipt) rememberApiMatchImportRefs(client, requirementId, [receipt])
  }, [client, requirementId, receipt])

  const originId = receipt?.sourceCandidateId
  const localContext = originId && originId === candidateId ? context : undefined
  const origin = useQuery({
    queryKey: ['candidateWorkflow', requirementId, 'api', 'generate', 'detail', originId],
    queryFn: () => generationCandidatesApi.detail(requirementId, 'api', 'generate', originId!),
    enabled: Boolean(originId && !localContext), retry: false,
  })
  const original = localContext ?? (origin.isSuccess && origin.data.candidateId === originId ? origin.data.apiMatchContext : undefined)
  const labels = original ? matchActionLabels(original.scenarios) : undefined

  function openReceipt(id: string) {
    const saved = recent.find(item => item.importId === id)
    const target = effective.find(item => item.importId === id)
    setEntry({ ...saved, importId: id, targetId: target?.targetId ?? saved?.targetId })
  }

  return <section aria-label="正式导入来源">
    <details><summary>查看正式导入来源</summary>
      {effective.map(item => <div key={item.importId}>
        <Button type="link" size="small" onClick={() => openReceipt(item.importId)}>查看 {item.label} 的生效回执</Button>
      </div>)}
      {recent.filter(item => !effective.some(target => target.importId === item.importId)).map(item => <div key={item.importId}>
        <Button type="link" size="small" onClick={() => openReceipt(item.importId)}>导入 {item.importId}</Button>
      </div>)}
      <form className={matchActionsClass} onSubmit={event => {
        event.preventDefault()
        if (typedId.trim()) openReceipt(typedId.trim())
      }}>
        <Input className="max-w-48" aria-label="导入回执 ID" placeholder="导入回执 ID" value={typedId}
          onChange={event => setTypedId(event.target.value)} />
        <Button htmlType="submit" disabled={!typedId.trim()}>查询回执</Button>
      </form>
    </details>
    <Modal open={Boolean(entry)} title="正式导入来源" width={720} onCancel={() => setEntry(undefined)} footer={null}>
      {read.isFetching ? <Skeleton paragraph={{ rows: 2 }} /> : null}
      {read.isError ? <Alert showIcon type="warning" title={getErrorMessage(read.error)}
        action={<Button onClick={() => void read.refetch()}>重试读取</Button>} /> : null}
      {receipt ? <div className="grid max-h-[60vh] gap-3 overflow-auto [overflow-wrap:anywhere]">
        <p className="m-0">导入回执 {receipt.importId} · 正式用例 {receipt.changedCaseIds.length} 条</p>
        {originId ? <p className="m-0">来源候选 <code>{originId}</code></p> : null}
        {origin.isError ? <Alert type="info" title="原候选详情暂不可用，动作以回执记录的 ID 为准。" /> : null}
        {receipt.apiMatchCaseSources ? <ApiMatchCaseSourceList labels={labels}
          rows={Object.entries(receipt.apiMatchCaseSources).map(([caseId, row]) => ({ ...row, caseId }))} />
          : <Alert type="info" title="此历史回执没有逐用例来源。" />}
        <MatchGaps gaps={original?.coverageGaps ?? []} labels={labels} />
        <ApiMatchOutputCoverage gaps={receipt.apiMatchCoverageGaps ?? []} labels={labels} />
      </div> : null}
    </Modal>
  </section>
}
