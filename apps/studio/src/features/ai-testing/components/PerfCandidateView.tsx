import { useRef, useState, type ReactNode } from 'react'
import { Alert, Button, Empty, Flex, Input, Tag } from 'antd'
import { SearchOutlined } from '@ant-design/icons'
import type { PerfReview } from '../api/generationCandidates.contract'
import { CaseDetails, PlanDetails, ScenarioDetails, type PerformanceArtifact } from './PerfItemDetails'
import { PerfReviewPanel } from './PerfReviewPanel'
import { PerfLinks, type PerfLocation } from './PerfLinks'

type Props = {
  content:string
  review?:PerfReview
  onChange?:(content:string)=>void
  location?:PerfLocation
}
type Entry = {id:string; name:string; priority?:string; sources?:string[]; detail:ReactNode}

function entries(v:PerformanceArtifact,{review,onChange}:Props):Entry[]{
  if(v.scenarios) return v.scenarios.map(s=>({id:s.id,name:s.name,priority:s.priority,detail:<ScenarioDetails item={s} review={review}/>}))
  if(v.plans) return v.plans.map(p=>({id:p.id,name:p.name,sources:p.scenarioIds,detail:<PlanDetails plan={p} review={review}
    change={onChange && (next=>onChange(JSON.stringify({...v,plans:v.plans?.map(old=>old===p?next:old)},null,2)))}/>}))
  return (v.cases??[]).map(c=>({id:c.planId,name:c.name,sources:[c.planId],detail:<CaseDetails item={c} review={review}/>}))
}

function VersionDetails({value,review}:{value:PerformanceArtifact;review?:PerfReview}){
  return <>
    {value.gaps.length>0 && <details className="py-2"><summary className="cursor-pointer text-app-status-warning-text">本版本待补充 · {value.gaps.length}</summary>
      {value.gaps.map((g,i)=><Alert key={i} type="warning" title={g.subject+' · '+g.reason} description={g.action}/>)}
    </details>}
    {review && <PerfReviewPanel review={review} final={Boolean(value.cases)}/>}
  </>
}

function Priority({value}:{value?:string}){
  return value?<Tag color={value==='P0'?'red':value==='P1'?'orange':'blue'}>{value}</Tag>:null
}

function Reader({rows,value,review,location}:Props & {rows:Entry[];value:PerformanceArtifact}){
  const label=value.scenarios?'场景':value.plans?'方案':'用例'
  const [id,setId]=useState(location?.itemId??rows[0]?.id)
  const [filter,setFilter]=useState('全部')
  const [query,setQuery]=useState('')
  const rail=useRef<HTMLDivElement>(null)
  const audit=review?.audit
  const checks=new Map(audit?.items.map(x=>[x.id,x]))
  const pending=audit?.items.filter(x=>x.state==='human').length??0
  const options=['全部',...Array.from(new Set(rows.flatMap(x=>x.priority?[x.priority]:[]))).sort(),...(pending?['待确认']:[])]
  const shown=rows.filter(x=>(filter==='全部'||x.priority===filter||(filter==='待确认'&&checks.get(x.id)?.state==='human'))&&x.name.toLowerCase().includes(query.trim().toLowerCase()))
  const shortName=(name:string)=>name.replace(/（[^（）]*）$/u,'')||name
  const titles=new Map<string,number>()
  for(const row of rows){const title=shortName(row.name);titles.set(title,(titles.get(title)??0)+1)}
  const current=shown.find(x=>x.id===id)??shown[0]
  const index=shown.indexOf(current)
  const result=current&&checks.get(current.id)
  const version=<VersionDetails value={value} review={review}/>
  function move(offset:number){
    const target=shown[index+offset]
    if(!target)return
    setId(target.id)
    const next=rail.current?.querySelectorAll('button')[index+offset]
    next?.scrollIntoView?.({block:'nearest'})
    if(rail.current?.contains(document.activeElement))next?.focus()
  }
  if(!rows.length)return <div className="overflow-auto p-4"><Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={'暂无'+label}/>{version}</div>
  return <div className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden text-app-surface-text narrow:flex-row"
    onKeyDown={event=>{
      if((event.target as Element).closest('input,textarea,select,[contenteditable],.ant-input-number'))return
      if(event.key==='ArrowUp'||event.key==='ArrowDown'){event.preventDefault();move(event.key==='ArrowUp'?-1:1)}
    }}>
    <section aria-label={label+'列表'} className="flex min-h-0 shrink-0 flex-col border-app-surface-border max-narrow:h-[44%] max-narrow:min-h-[175px] max-narrow:border-b narrow:w-[27%] narrow:min-w-[224px] narrow:max-w-[320px] narrow:border-r">
      <div className="grid gap-2 border-b border-app-surface-border p-4 max-narrow:p-2">
        <div className="flex items-center justify-between"><strong>{label}列表</strong><span className="text-xs text-app-surface-text-muted">{shown.length} / {rows.length} 项</span></div>
        <Input allowClear prefix={<SearchOutlined/>} aria-label={'搜索'+label} placeholder={'搜索'+label+'名称'} value={query} onChange={e=>setQuery(e.target.value)}/>
        {options.length>1 && <Flex wrap gap={4}>{options.map(t=><Button key={t} type={filter===t?'primary':'text'} size="small" aria-pressed={filter===t} onClick={()=>setFilter(t)}>{t}</Button>)}</Flex>}
      </div>
      <div className="min-h-0 overflow-auto px-2" ref={rail}>
        {shown.map(x=><button type="button" key={x.id} title={x.name} aria-pressed={x===current} onClick={()=>setId(x.id)}
          className="flex w-full items-start gap-1 rounded-md border-0 border-b border-app-surface-border bg-transparent px-2 py-3 text-left text-app-surface-text hover:bg-app-surface-hover aria-pressed:bg-app-accent-selection aria-pressed:text-app-accent">
          <Priority value={x.priority}/><span className="line-clamp-2 min-w-0 break-all">{titles.get(shortName(x.name))===1?shortName(x.name):x.name}</span>
        </button>)}
      </div>
    </section>
    {current?<section className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden" aria-label={label+'详情'}>
      <div className="flex flex-wrap items-center gap-2 border-b border-app-surface-border px-4 py-2">
        <span className="mr-auto text-app-surface-text-muted">{index+1} / {shown.length}</span>
        <Button size="small" type="text" disabled={!index} onClick={()=>move(-1)}>上一条</Button>
        <Button size="small" type="text" disabled={index===shown.length-1} onClick={()=>move(1)}>下一条</Button>
      </div>
      <div key={current.id} tabIndex={0} className="min-h-0 flex-1 overflow-auto break-words p-4">
        <div className="mx-auto grid max-w-[960px] gap-4">
          <div className="flex min-w-0 items-start gap-2"><Priority value={current.priority}/><strong className="min-w-0 break-words text-base">{current.name}</strong></div>
          {current.detail}
          {result && result.issues.length>0 && <details><summary className="cursor-pointer text-app-status-warning-text">{result.state==='human'?'本条待确认':'本条环境准备'} · {result.issues.length}</summary>
            {result.issues.map((issue,i)=><div className="py-2" key={i}><Tag>{issue.kind==='prepare'?'环境准备':issue.kind==='upstream'?'需修订上游':'待确认'}</Tag>{issue.reason}<div className="text-app-surface-text-muted">{issue.action}</div></div>)}
          </details>}
          {location && <PerfLinks location={location} item={current}/>}
          <details className="border-t border-app-surface-border pt-3"><summary className="cursor-pointer text-app-surface-text-muted">版本审查与覆盖 {pending?' · '+pending+' 项待确认':''}{value.gaps.length?' · '+value.gaps.length+' 项待补充':''}</summary>
            <div className="pt-3">{version}</div>
          </details>
        </div>
      </div>
    </section>:<Empty className="m-auto" description={'没有匹配的'+label}/>}
  </div>
}

export function PerfCandidateView(props:Props){
  let value:PerformanceArtifact
  let rows:Entry[]
  try{
    value=JSON.parse(props.content)
    if(!Array.isArray(value?.gaps)||(!value.scenarios&&!value.plans&&!value.cases)
      ||(props.onChange&&!value.plans)||value.plans?.some(p=>!p.load||!p.origins||![p.scenarioIds,p.targets,p.datasets,p.stopConditions].every(Array.isArray))
      ||value.scenarios?.some(s=>![s.observations,s.dataNeeds,s.evidence,s.interfaceIds,s.risks].every(Array.isArray)||typeof s.hypothesis!=='string'||typeof s.experiment!=='string')
      ||value.cases?.some(c=>c.chains.some(ch=>ch.steps.some(t=>!Array.isArray(t.expectedStatuses)||!Array.isArray(t.extract)))))throw new Error()
    rows=entries(value,props)
    if(rows.some(x=>typeof x.name!=='string'))throw new Error()
  }catch{
    return <Alert type="warning" title="请切换至 JSON 修正候选格式"/>
  }
  return <Reader {...props} rows={rows} value={value}/>
}
