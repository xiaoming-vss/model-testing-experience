import { Alert, Collapse, Tag } from 'antd'
import type { PerfAudit } from '../api/generationCandidates.contract'

const labels = {pass:'审查通过', fixed:'已自动修正', human:'待人工确认', unreviewed:'未完成审查'}
export function PerfAuditPanel({audit}: {audit: PerfAudit}) {
  const {items, status} = audit
  const decisions = items.filter(row => row.state === 'human')
  const changed = items.filter(row => row.changes.length)
  const ready = items.filter(row => row.issues.some(x => x.kind === 'prepare'))
  const sections = [
    {key:'human', label:'待人工确认', rows:decisions},
    {key:'changes', label:'修正前后对比', rows:changed},
    {key:'prepare', label:'待环境准备', rows:ready},
    {key:'initial', label:'首轮模型意见', rows:items.filter((_,i)=>audit.initial.some(x=>x.index===i+1))},
  ]
  return <section aria-label="AI 质量审查" className="grid min-w-0 gap-3 rounded-lg border border-app-surface-divider p-3">
    <div className="flex flex-wrap items-center justify-between gap-3"><strong>AI 质量审查</strong>
      <Tag color={status === 'verified' ? 'green' : 'orange'}>{status === 'verified' ? '已完成二次复核' : status === 'incomplete' ? '审查未完成' : '仅规则检查'}</Tag></div>
    {status !== 'verified' && <Alert type="info" title="当前内容没有完整的独立复核结论，可在侧栏发起 AI 审查与修正。" />}
    <div className="flex flex-wrap gap-x-1 gap-y-2">{Object.entries(labels).map(([key,title]) => {
      const total = items.filter(row => row.state === key).length
      return total > 0 && <Tag key={key}>{title} {total}</Tag>
    })}<Tag>待环境准备 {ready.length}</Tag></div>
    <span className="text-xs leading-5 text-app-surface-text-muted">环境准备单独统计，可与质量状态重叠。审查不运行压测。</span>
    <Collapse size="small" items={sections.filter(s=>s.rows.length).map(s=>({
      key:s.key,label:s.label+' · '+s.rows.length+' 项',children:s.rows.map(row=>
        <div key={row.id} className="grid min-w-0 gap-2 border-b border-app-surface-divider py-3">
          <strong>{row.name}</strong>
          {s.key === 'changes' ? row.changes.map(item=><div key={item.path} className="grid min-w-0 gap-1.5">
            <span>{item.reason}</span><code>{item.path}</code>
            <div className="grid gap-2 md:grid-cols-2">{[item.before,item.after].map((text,i)=><div key={i} className="min-w-0 rounded-md bg-app-surface-hover p-2">
              <b>{i ? '修正后' : '修正前'}</b><pre className="whitespace-pre-wrap break-all text-xs">{text}</pre></div>)}</div>
          </div>) : (s.key==='initial' ? audit.initial.filter(x=>x.index===items.indexOf(row)+1) : row.issues.filter(x=>(x.kind==='prepare')===(s.key==='prepare'))).map((x,i)=>
            <div key={i}>{x.kind==='upstream' && <Tag color="gold">需修订上游</Tag>}{x.reason}{x.action && <div className="text-app-surface-text-muted">{x.action}</div>}</div>)}
        </div>),
    }))} />
  </section>
}
