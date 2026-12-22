import { Button } from 'antd'
import { useState } from 'react'
import { randomId } from '@/shared/utils/crypto'
import { notify } from '@/shared/utils/toast'
import { generationCandidatesApi } from '../api/generationCandidates.api'
import type { CandidateDetail } from '../api/generationCandidates.contract'
import { StageRunModal } from './StageRunModal'

export function PerfAuditAction({projectId,requirementId,stage,candidate,disabled,perform}: {
  projectId: string; requirementId: string; stage: string; candidate: CandidateDetail
  disabled: boolean; perform: (action:()=>Promise<void>)=>void
}) {
  const [open,setOpen]=useState(false)
  const [requestId,setRequestId]=useState(randomId)
  const attempt = candidate.currentAttemptId
  if (!attempt || candidate.disposition !== 'available') return null
  function start(connectionId:string) {
    setOpen(false)
    perform(async()=>{
      await generationCandidatesApi.revise(requirementId,'perf',stage,candidate.candidateId,{
        connectionId, requestId, expectedAttemptId:attempt!, expectedCandidateToken:candidate.candidateToken,
        perfReviewOnly:true, instruction:'独立审查当前候选，定向修正可验证的问题并复核，保留冻结来源。',
      })
      setRequestId(randomId())
      notify.success({title:'已开始 AI 审查',description:'结果将保存为新候选，保留原版本。'})
    })
  }
  return <>
    <Button block disabled={disabled} onClick={()=>setOpen(true)}>AI 审查与修正</Button>
    <StageRunModal open={open} projectId={projectId} title="AI 审查与修正" okText="开始审查"
      showInstruction={false} gitlabMode="none" onCancel={() => setOpen(false)} onConfirm={({ connectionId }) => start(connectionId)}>
      独立审查版本 {candidate.candidateId.slice(0,8)}，最多修正一轮，再单独复核。结果仅保存为新候选，保留原版本。
    </StageRunModal>
  </>
}
