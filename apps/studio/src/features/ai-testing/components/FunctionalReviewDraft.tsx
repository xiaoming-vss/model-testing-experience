import { useState } from 'react'
import { Alert, Button, Spin } from 'antd'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useProjectAccess } from '@/domain/projects/hooks/useProjectAccess'
import { randomId } from '@/shared/utils/crypto'
import { notify } from '@/shared/utils/toast'
import { getErrorMessage } from '@/utils/format'
import { generationCandidatesApi } from '../api/generationCandidates.api'
import type { ReviewDraft } from '../api/generationCandidates.contract'

type Props = { projectId: string; requirementId: string; attemptId: string }

export function FunctionalReviewDraft({ projectId, requirementId, attemptId }: Props) {
  const access = useProjectAccess(projectId)
  const client = useQueryClient()
  const [open, setOpen] = useState(false)
  const [requestId] = useState(() => randomId())
  const draft = useQuery({
    queryKey: ['candidateWorkflow', requirementId, 'reviewDraft', attemptId],
    queryFn: () => generationCandidatesApi.reviewDraft(requirementId, attemptId),
    enabled: open && access.can('execute'),
    retry: false,
  })
  const resume = useMutation({
    mutationFn: (data: ReviewDraft) => generationCandidatesApi.run(requirementId, 'function', 'detailed_cases', {
      requestId, connectionId: data.connectionId, instruction: data.instruction,
      resumeReviewId: data.attemptId,
      ...(data.generationMode === 'trial'
        ? { generationMode: 'trial', sourceSelections: data.sourceSelections }
        : { generationMode: 'current' }),
    }),
    onSuccess: () => {
      notify.success({ title: '已继续审核', description: '审核完成后将生成新候选。' })
      void client.invalidateQueries({ queryKey: ['generationChain', requirementId] })
      void client.invalidateQueries({ queryKey: ['candidateWorkflow', requirementId] })
    },
  })
  if (!access.can('execute')) return null
  const data = draft.data
  return <section className="flex flex-col gap-2 p-3" aria-label="未审核草稿">
    <strong>未审核草稿</strong>
    <span>仅供查看，不能采用或入库。继续审核沿用原模型与来源。</span>
    <Button onClick={() => setOpen(!open)} aria-expanded={open}>{open ? '收起草稿' : '查看草稿'}</Button>
    {open && draft.isLoading && <Spin />}
    {open && draft.error && <Alert type="error" title={getErrorMessage(draft.error)} />}
    {open && data && <>
      <Button type="primary" loading={resume.isPending} disabled={resume.isSuccess}
        onClick={() => resume.mutate(data)}>{data.partial ? '补齐并继续审核' : '继续审核'}（{data.cases.length} 条）</Button>
      {resume.error && <Alert type="error" title={getErrorMessage(resume.error)} />}
      <div className="max-h-96 overflow-auto">
        {data.cases.map(row => <details key={row.case_id} className="py-2">
          <summary className="cursor-pointer">{row.case_title}</summary>
          {row.precondition.map((line, index) => <p key={index}>前置条件 {line}</p>)}
          {row.test_steps.map((step, index) => <div className="mt-2" key={index}>
            <div>操作 {step}</div>
            <div>预期 {row.expected_results[index]}</div>
          </div>)}
        </details>)}
      </div>
    </>}
  </section>
}
