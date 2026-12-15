import type { PerfReview } from '../api/generationCandidates.contract'
import { useState } from 'react'
import { BusinessLoadPreview } from '@/shared/components/BusinessLoadPreview'
import { Alert, Button, InputNumber, Progress, Tag } from 'antd'

type Scenario = {
  id: string; name: string; priority: string; hypothesis: string; experiment: string
  interfaceIds: string[]; observations: string[]; dataNeeds: string[]; risks: string[]
  evidence: { kind: string; path?: string; startLine?: number; endLine?: number; pin?: {commit: string}; fact: string; sourceRef?: string }[]
}
type Plan = {
  id: string; name: string; scenarioIds: string[]
  load: { model: string; ratePerSecond?: number; durationSec?: number; finalDownSec?: number; vus?: number
    stages?: { target: number; rampSec: number; holdSec: number }[]
    allocations?: { scenarioId: string; weightPct: number; maxVUs: number }[] }
  targets: {scope: string; metric: string; value: number; op: string; origin: string; basis?:string}[]
  datasets: {key: string; columns: string[]}[]
  origins: Record<string, { origin: string; basis: string }>
  stopConditions: string[]
}
type Case = {planId: string; name: string; chains: {scenarioId: string; steps: {name: string; interfaceId: string; path: string; expectedStatuses: number[]; extract: {name: string}[]; body?:unknown; checks?: {type:string;path?:string;op:string;value?:unknown}[]; thinkTimeMs?:number }[]}[]}
export type PerformanceArtifact = {scenarios?: Scenario[]; plans?: Plan[]; cases?: Case[]; gaps: {subject: string; reason: string; action: string}[]}

const detailStack = "grid min-w-0 gap-3 break-words"
const origins: Record<string,string> = { requirement: '需求', user: '用户指定', suggestion: 'AI 建议' }
const models: Record<string,string> = { mixed_arrival: '混合业务', vus: '固定并发', request_rate: '固定请求速率', arrival_rate: '固定到达率', staged_vus: '阶段负载' }

export function PlanDetails({ plan, change, review }: { review?:PerfReview; plan: Plan; change?: (next: Plan) => void }) {
  const {load} = plan
  const total = load.allocations?.reduce((sum,x) => sum + x.weightPct,0)
  function adjust(next: Plan['load'], path: string) {
    change?.({...plan, load:next, origins:{ ...plan.origins, [path]: {origin:'user',basis:'manual_edit'} }})
  }
  return <div className={detailStack}>
    <div className="rounded-lg bg-app-accent-surface p-4"><Tag color="blue">{models[load.model]}</Tag> {load.vus ? load.vus + ' VU' : load.ratePerSecond ? load.ratePerSecond + (load.model === 'request_rate' ? ' 请求/秒' : ' 次业务启动/秒') : ''} {load.durationSec ? load.durationSec + ' 秒' : ''}</div>
    {change && <div className="flex flex-wrap gap-3">
      {(['ratePerSecond','durationSec','vus'] as const).map(k => load[k] != null && <label key={k}>
        {{ratePerSecond:'每秒速率',durationSec:'持续秒数',vus:'并发用户'}[k]} <InputNumber min={1} precision={0} value={load[k]} onChange={n => n && adjust({...load,[k]:n},'/load/'+k)}/>
      </label>)}
    </div>}
    {total !== undefined && total !== 100 && <Alert type="error" title={'当前配比 '+total+'%，请调整到 100% 后保存'}/>}
    <BusinessLoadPreview rate={load.vus ?? load.ratePerSecond ?? 0} duration={load.durationSec ?? 0} stages={load.stages} down={load.finalDownSec} unit={load.vus || load.stages ? 'VU' : load.model === 'request_rate' ? '请求/秒' : '次/秒'}/>
    {load.allocations?.map((x,i) => <div key={x.scenarioId}>
      <b>{x.scenarioId}</b> {(load.ratePerSecond ?? 0) * x.weightPct / 100} 次/秒 最多 {x.maxVUs} VU
      {change && <label className="ml-2 inline-flex items-center gap-1">占比 <InputNumber aria-label={x.scenarioId+' 占比'} min={1} max={100} precision={0} value={x.weightPct} onChange={n => n && adjust({...load,allocations:load.allocations?.map((old,j) => j === i ? {...old,weightPct:n} : old)},'/load/allocations/'+i+'/weightPct')}/> %</label>}
      <Progress percent={x.weightPct} size="small" />
    </div>)}
    {load.stages?.map((s,i) => <div key={i}>阶段 {i+1} {s.rampSec} 秒内升降到 {s.target} VU，保持 {s.holdSec} 秒</div>)}
    <strong>性能指标</strong>
    {plan.targets.map((t,i) => <div key={i}><Tag>{origins[t.origin]}</Tag>{t.scope === 'case' ? '整条用例' : endpoint(t.scope,review)} · {t.metric === 'p95_ms' ? 'P95 耗时' : t.metric === 'error_ratio' ? '错误率' : '每秒成功次数'} {t.op === 'lte' ? '≤' : '≥'} {t.metric === 'error_ratio' ? (t.value*100)+'%' : t.value+(t.metric === 'p95_ms' ? ' ms' : '')}</div>)}
    <details><summary className="cursor-pointer">数据准备与停止条件</summary>
    {plan.datasets.map(d => <div key={d.key}>测试数据 {d.key} · {d.columns.join('、')}</div>)}
    {plan.stopConditions.map((s,i) => <div key={i}>停止条件 {s}</div>)}
    </details>
    <details><summary className="cursor-pointer">参数与指标依据</summary>{plan.targets.map((t,i)=>t.basis && <p key={i}>{t.basis}</p>)}{Object.entries(plan.origins).map(([k,v]) => <p key={k}>{k} · {origins[v.origin]} · {v.basis === 'manual_edit' ? '手动调整' : v.basis}</p>)}</details>
  </div>
}

function endpoint(id:string,review?:PerfReview) {
  const api=review?.interfaces.find(x=>x.id===id)
  return api ? api.method+' '+api.path : id
}

function Excerpt({text}:{text:string}) {
  const [full,setFull]=useState(false)
  const first=text.match(/^.{40,160}?[。！？]/u)?.[0] ?? Array.from(text).slice(0,140).join('')
  const clipped=first.length+28<text.length
  return <div className="whitespace-pre-wrap leading-7">{clipped&&!full?first+'…':text}
    {clipped && <Button size="small" type="link" onClick={()=>setFull(!full)}>{full?'收起':'展开全文'}</Button>}
  </div>
}

export function ScenarioDetails({item:s,review}:{item:Scenario;review?:PerfReview}) {
  return <div className={detailStack}>
    <div className="rounded-lg bg-app-accent-surface p-4">
      <strong className="text-app-accent">要验证的风险</strong>
      <Excerpt text={s.hypothesis}/>
    </div>
    <div><strong>怎么验证</strong><Excerpt text={s.experiment}/></div>
    <div><strong>重点观察</strong>
      {s.observations.slice(0,3).map((v,i)=><div className="mt-1" key={i}>· {v}</div>)}
      {s.observations.length>3 && <details><summary className="cursor-pointer pt-1 text-xs text-app-accent">另有 {s.observations.length-3} 项指标</summary>{s.observations.slice(3).map((v,i)=><div key={i}>· {v}</div>)}</details>}
    </div>
    <details><summary className="cursor-pointer">关联接口 · {s.interfaceIds.length}</summary>
      {s.interfaceIds.map(id=><code className="block break-all" key={id}>{endpoint(id,review)}</code>)}
    </details>
    <details><summary className="cursor-pointer">分析依据 · {s.evidence.length}</summary>
      {s.evidence.map((e,i) => <div key={i} className="mt-2 rounded-lg bg-app-surface-hover p-3">
        <code className="text-xs">{e.path ? e.path+'#L'+e.startLine+'–'+e.endLine+' @ '+e.pin?.commit.slice(0,8) : e.sourceRef}</code>
        <div>{e.fact}</div>
      </div>)}
    </details>
    {(s.risks.length+s.dataNeeds.length)>0 && <details><summary className="cursor-pointer">注意事项与数据准备</summary>
      {[...s.risks,...s.dataNeeds].map((v,i)=><p key={i}>{v}</p>)}
    </details>}
  </div>
}

export function CaseDetails({item,review}:{item:Case;review?:PerfReview}) {
  return <div className={detailStack}>{item.chains.map((chain,j)=><div key={chain.scenarioId}>
    {item.chains.length>1 && <strong>请求链 {j+1} · {chain.scenarioId}</strong>}
    {chain.steps.map((step,i)=>{
      const api=review?.interfaces.find(row=>row.id===step.interfaceId)
      return <div className="grid min-w-0 gap-2 border-b border-app-surface-border py-3" key={i}>
        <strong>{i+1}. {step.name}</strong>
        <code className="break-all rounded-md bg-app-surface-hover p-3">{api?.method} {step.path || api?.path}</code>
        <div>预期状态 HTTP {step.expectedStatuses.join(' / ')}</div>
        {step.checks?.map((check,k)=><div key={k}>业务断言 {check.path || check.type} {check.op==='exists'?'存在':(check.op==='eq'?'=':check.op)+' '+JSON.stringify(check.value)}</div>)}
        {Boolean(step.thinkTimeMs) && <div>等待时间 {step.thinkTimeMs} ms</div>}
        <details><summary className="cursor-pointer">请求参数与响应提取</summary>
          <div>接口标识 {step.interfaceId}</div>
          <div>提取变量 {step.extract.map(e=>e.name).join('、')||'无'}</div>
          <pre className="whitespace-pre-wrap break-all text-xs">{JSON.stringify({body:step.body,extract:step.extract},null,2)}</pre>
        </details>
      </div>
    })}
  </div>)}</div>
}
