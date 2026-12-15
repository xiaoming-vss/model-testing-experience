import { useState } from 'react'
import { useQueries, useQuery } from '@tanstack/react-query'
import { Pagination, Spin } from 'antd'
import { generationCandidatesApi as api } from '../api/generationCandidates.api'
import type { CandidateDetail } from '../api/generationCandidates.contract'
import type { PerfTarget } from '../hooks/useRequirementGenerationChain'
import type { PerformanceArtifact } from './PerfItemDetails'

export type PerfLocation = {
  requirementId:string
  stage:string
  candidate:CandidateDetail
  itemId?:string
  open:(target:PerfTarget)=>void
}
type Props = {location:PerfLocation; item:{id:string; sources?:string[]}}
const labels:Record<string,string>={perf_cases:'用例',perf_plans:'方案',perf_scenarios:'场景'}
const pageSize=4

function Matches({location,item,stage,candidate,up}:{stage:string;candidate:CandidateDetail;up:boolean}&Props) {
  if(!up&&!candidate.sourceTrace?.some(t=>t.chainKind==='perf'&&t.stage===location.stage
    &&t.candidateId===location.candidate.candidateId&&t.snapshotId===location.candidate.snapshotId))return null
  let value:PerformanceArtifact
  try{value=JSON.parse(candidate.content)}catch{return null}
  const rows=up?(value?.scenarios??value?.plans):stage==='perf_plans'?value?.plans:value?.cases
  if(!Array.isArray(rows))return null
  const links=rows.flatMap(row=>{
    const itemId='planId' in row?row.planId:row.id
    const match=up?item.sources?.includes(itemId):'scenarioIds' in row?row.scenarioIds.includes(item.id):itemId===item.id
    return match?[<button type="button" className="flex w-full items-center justify-between gap-2 border-0 border-b border-app-surface-border bg-transparent py-2 text-left text-app-accent hover:bg-app-surface-hover"
      key={itemId} onClick={()=>location.open({stage,itemId,candidateId:candidate.candidateId,snapshotId:candidate.snapshotId})}>
      <span>{row.name}</span><span className="shrink-0 text-xs text-app-surface-text-muted">{candidate.isCurrent?'已采用':'候选'} {candidate.candidateId.slice(0,8)} ›</span>
    </button>]:[]
  })
  return links.length?<>{links}</>:null
}

function LinkPage({location,item,stage,up}:Props & {stage:string;up:boolean}){
  const [page,setPage]=useState(1)
  const {requirementId,candidate}=location
  const source=candidate.sourceTrace?.find(t=>t.chainKind==='perf'&&t.stage===stage)
  const list=useQuery({
    queryKey:['candidateWorkflow',requirementId,'perf',stage,'links',page],
    queryFn:()=>api.list(requirementId,'perf',stage,page,pageSize), enabled:!up,
  })
  const targets=up?(source?[source]:[]):list.data?.items.filter(x=>x.disposition==='available')??[]
  const details=useQueries({queries:targets.map(t=>({
    queryKey:['candidateWorkflow',requirementId,'perf',stage,'detail',t.candidateId],
    queryFn:()=>api.detail(requirementId,'perf',stage,t.candidateId),staleTime:15000,
  }))})
  const busy=(!up&&list.isPending)||details.some(d=>d.isPending)
  const failed=(!up&&list.isError)||details.some((d,i)=>d.isError||d.data&&d.data.snapshotId!==targets[i].snapshotId)
  return <div className="grid gap-2 pt-2">
    {busy&&<Spin size="small"/>}
    {failed&&<span className="text-app-status-warning-text">部分关联版本无法读取或已更新</span>}
    <div className="empty:hidden peer">{details.map(({data},i)=>data&&data.snapshotId===targets[i].snapshotId
      ?<Matches key={data.candidateId} location={location} item={item} stage={stage} candidate={data} up={up}/>:null)}</div>
    {!busy&&!failed&&<span className="hidden text-app-surface-text-muted peer-empty:block">{up?'未找到匹配的冻结来源':'本页候选没有关联条目'}</span>}
    {!up&&Number(list.data?.total)>pageSize&&<Pagination size="small" simple current={page} pageSize={pageSize} total={list.data?.total} onChange={setPage} showSizeChanger={false}/>}
  </div>
}

function Related({stage,up,...props}:Props & {stage:string;up:boolean}){
  const [open,setOpen]=useState(false)
  return <details onToggle={e=>setOpen(e.currentTarget.open)}>
    <summary className="cursor-pointer text-app-accent">{up?'来源':'关联'}{labels[stage]}</summary>
    {open&&<LinkPage {...props} stage={stage} up={up}/>}
  </details>
}

export function PerfLinks(props:Props){
  const {stage}=props.location
  return <>
    {stage!=='perf_scenarios'&&<Related {...props} stage={stage==='perf_cases'?'perf_plans':'perf_scenarios'} up/>}
    {stage!=='perf_cases'&&<Related {...props} stage={stage==='perf_scenarios'?'perf_plans':'perf_cases'} up={false}/>}
  </>
}
