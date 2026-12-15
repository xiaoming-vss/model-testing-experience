import { BusinessLoadPreview } from '@/shared/components/BusinessLoadPreview'
import { Button, Select, Tag } from 'antd'
import { createPerfStep, type PerfCaseFormValues } from '../utils/perfCaseForm'
import type { PerfChain } from '../utils/perfLoadModel'
import { PerfNumericField } from './PerfNumericField'

type Props = { form: PerfCaseFormValues; disabled: boolean; onChange: (form: PerfCaseFormValues) => void }

export function PerfMixedEditor({ form, disabled, onChange }: Props) {
  const { load, steps, data } = form
  const chains = load.chains ?? []
  const patch = (next: Partial<typeof load>) => onChange({ ...form, load: { ...load, ...next } })
  function update(id: string, change: Partial<PerfChain>) {
    patch({ chains: chains.map(c => c.scenarioId === id ? { ...c, ...change } : c) })
  }
  function add() {
    let i = chains.length + 1
    while (chains.some(c => c.scenarioId === 'chain' + i)) i++
    const id = 'chain' + i
    const chain = { scenarioId: id, weightPct: 50, preAllocatedVUs: 1, maxVUs: 10, dataNames: [] }
    const initial = { ...chain, scenarioId: 'chain1', dataNames: data.map(d => d.name) }
    onChange({ ...form, load: { ...load, model: 'mixed_arrival', chains: chains.length ? [...chains, chain] : [initial, { ...chain, scenarioId: 'chain2' }] },
      steps: [...steps.map(s => ({...s, chainId: s.chainId ?? 'chain1'})), createPerfStep({name:'step-1',chainId:chains.length ? id : 'chain2'})] })
  }
  if (!chains.length) return <div className="px-4 pb-3"><Button disabled={disabled} onClick={add}>转为混合业务</Button></div>
  const total = chains.reduce((sum,c) => sum+c.weightPct,0)
  return <section className="grid gap-3 p-4">
    <div className="flex flex-wrap items-center gap-2 text-xs"><b>混合业务</b><Tag color={total === 100 ? 'green' : 'orange'}>配比 {total}%</Tag>
      最多 {chains.reduce((sum,c) => sum+c.maxVUs,0)} VU
      <Button size="small" disabled={disabled} onClick={add}>添加业务链</Button>
      <Button size="small" disabled={disabled} onClick={() => {
        const single = { ...load, model: 'arrival_rate' as const, timeUnit: '1s' as const }
        delete single.chains
        onChange({ ...form, load: single, steps: steps.map(s => ({...s,chainId:undefined})) })
      }}>合并为串行步骤</Button>
    </div>
    <div className="grid gap-3 sm:grid-cols-2">
      <PerfNumericField label="每秒业务启动数" value={load.rate} disabled={disabled} onChange={rate => patch({rate})}/>
      <PerfNumericField label="持续时间（秒）" value={load.durationSeconds} disabled={disabled} onChange={durationSeconds => patch({durationSeconds})}/>
    </div>
    <BusinessLoadPreview rate={load.rate} duration={load.durationSeconds} unit="次/秒" />
    {chains.map(c => <div key={c.scenarioId} className="grid gap-3 border-t border-app-surface-divider pt-3">
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <b>{c.scenarioId}</b> {load.rate*c.weightPct/100} 次/秒 预计启动 {load.rate*c.weightPct*load.durationSeconds/100} 次
        <Button size="small" disabled={disabled} onClick={() => {
          const next = [...steps]
          const index = steps.map(s => s.chainId).lastIndexOf(c.scenarioId)
          next.splice(index < 0 ? steps.length : index+1,0,createPerfStep({chainId:c.scenarioId,name:'step-'+(steps.length+1)}))
          onChange({...form,steps:next})
        }}>添加步骤</Button>
        {chains.length > 2 && <Button size="small" disabled={disabled || steps.some(s => s.chainId === c.scenarioId)} onClick={() => patch({chains:chains.filter(row => row !== c)})}>移除空链</Button>}
      </div>
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
        <PerfNumericField label="占比（%）" value={c.weightPct} disabled={disabled} onChange={weightPct => update(c.scenarioId,{weightPct})}/>
        <PerfNumericField label="预分配 VU" value={c.preAllocatedVUs} disabled={disabled} onChange={preAllocatedVUs => update(c.scenarioId,{preAllocatedVUs})}/>
        <PerfNumericField label="最大 VU" value={c.maxVUs} disabled={disabled} onChange={maxVUs => update(c.scenarioId,{maxVUs})}/>
      </div>
      {data.length > 0 && <Select mode="multiple" placeholder="绑定数据引用" aria-label={c.scenarioId+' 数据引用'} disabled={disabled}
        value={c.dataNames} options={data.map(d => ({label:d.name,value:d.name,disabled:chains.some(x=>x!==c && x.dataNames.includes(d.name))}))}
        onChange={dataNames => update(c.scenarioId,{dataNames})}/>}
    </div>)}
  </section>
}
