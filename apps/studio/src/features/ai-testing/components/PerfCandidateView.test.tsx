import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { generationCandidatesApi } from "../api/generationCandidates.api"
import type { CandidateDetail } from "../api/generationCandidates.contract"
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { TestThemeProvider } from '@/test/TestThemeProvider'
import { PerfCandidateView } from './PerfCandidateView'

afterEach(()=>{ cleanup();vi.restoreAllMocks() })

it('修改业务分配保留其他链，更新输入依据并提示占比缺口', () => {
  const update=vi.fn()
  const plan = {id:'peak',name:'混合业务负载',scenarioIds:['browse','order'],origins:{},targets:[],datasets:[],stopConditions:[],
    load:{model:'mixed_arrival',durationSec:30,ratePerSecond:10,allocations:[
      {scenarioId:'browse',weightPct:70,maxVUs:20},{scenarioId:'order',weightPct:30,maxVUs:10},
    ]}}
  const view = (content:string) => <TestThemeProvider><PerfCandidateView content={content} onChange={update}/></TestThemeProvider>
  const {rerender} = render(view(JSON.stringify({plans:[plan],gaps:[]})))
  expect(screen.getByRole('img',{name:'目标负载随时间变化'})).toBeTruthy()
  fireEvent.change(screen.getByLabelText('browse 占比'),{target:{value:'60'}})
  const text = update.mock.calls.at(-1)?.[0]
  const edited=JSON.parse(text).plans[0]
  expect(edited.origins['/load/allocations/0/weightPct'].basis).toBe('manual_edit')
  expect(edited.load.allocations[1].weightPct).toBe(30)
  rerender(view(text))
  expect(screen.getByText(/当前配比 90%/)).toBeTruthy()
})

it('区分直接步骤与待补充接口，并展示绑定和可用环境数量', () => {
  const review = {
    interfaces: ['直接请求','待补充'].map((status,i) => ({id:String(i),path:'/tasks/'+i,method:'GET',repository:'mgr',status,reason:''})),
    checks: [], variables: ['TOKEN'], matchingEnvironments: 0, datasets: ['plan:ids'], prerequisites: [],
  }
  render(<TestThemeProvider><PerfCandidateView review={review} content='{"cases":[],"gaps":[]}'/></TestThemeProvider>)
  expect(screen.getByText('直接请求 1 / 2')).toBeTruthy()
  expect(screen.getByText(/变量齐全的可用环境 0 个/)).toBeTruthy()
  expect(screen.getByText(/需绑定 1 组数据/)).toBeTruthy()
})

it('独立审查把修订记录与待准备事项分开计数', () => {
  const review = {
    interfaces: [], checks: [], variables: [], matchingEnvironments: 0, datasets: [], prerequisites: [],
    audit: {status:'verified' as const, initial:[], items:[{
      id:'plan',name:'回调',state:'fixed' as const,
      changes:[{path:'/body/id',before:'old',after:'new',reason:'修正映射'}],
      issues:[{index:1,kind:'prepare' as const,reason:'隔离写入',action:'测试租户'}],
    }]},
  }
  render(<TestThemeProvider><PerfCandidateView review={review} content='{"cases":[],"gaps":[]}'/></TestThemeProvider>)
  expect(screen.getByText('已自动修正 1')).toBeTruthy()
  expect(screen.getByText('待环境准备 1')).toBeTruthy()
  fireEvent.click(screen.getByText('修正前后对比 · 1 项'))
  expect(screen.getByText('old')).toBeTruthy()
  expect(screen.getByText('new')).toBeTruthy()
})

it('按优先级与名称筛选场景，逐条阅读时保持长文和版本信息折叠', () => {
  const scenarios=['进度轮询','结果查询','任务提交'].map((name,i)=>({
    id:String(i),priority:i?'P1':'P0',name,hypothesis:name+'风险',experiment:'按并发分组'.repeat(40),
    observations:['P95'],evidence:[],dataNeeds:[],risks:[],interfaceIds:[],
  }))
  render(<TestThemeProvider><PerfCandidateView content={JSON.stringify({scenarios,gaps:[]})}/></TestThemeProvider>)
  expect(screen.getByText('进度轮询风险')).toBeTruthy()
  fireEvent.click(screen.getByText('展开全文'))
  expect(screen.getByText('收起')).toBeTruthy()
  fireEvent.click(screen.getByRole('button',{name:'P1'}))
  expect(screen.getByText('结果查询风险')).toBeTruthy()
  fireEvent.click(screen.getByText('下一条'))
  expect(screen.getByText('任务提交风险')).toBeTruthy()
  const search=screen.getByLabelText('搜索场景')
  fireEvent.change(search,{target:{value:'结果'}})
  expect(screen.getByText('结果查询风险')).toBeTruthy()
  fireEvent.change(search,{target:{value:'不存在'}})
  expect(screen.getByText('没有匹配的场景')).toBeTruthy()
})

it('用例按步骤展示响应断言，参数默认收起',()=>{
  const step={name:'获取结果',path:'/tasks',expectedStatuses:[200],checks:[{path:'code',op:'eq',value:0}],extract:[]}
  const cases=[{name:'查看结果',planId:'p',chains:[{scenarioId:'s',steps:[step]}]}]
  render(<TestThemeProvider><PerfCandidateView content={JSON.stringify({cases,gaps:[]})}/></TestThemeProvider>)
  expect(screen.getByText(/业务断言 code = 0/)).toBeTruthy()
  expect(screen.getByText('请求参数与响应提取').closest('details')?.open).toBe(false)
})

it('展开关联用例后仅匹配当前方案的冻结快照，跳转到目标计划条目',async()=>{
  const client=new QueryClient({defaultOptions:{queries:{retry:false}}})
  const open=vi.fn()
  const plan={id:'p',name:'进度',scenarioIds:['s'],origins:{},targets:[],datasets:[],stopConditions:[],load:{model:'vus',vus:10,durationSec:60}}
  const content=JSON.stringify({plans:[plan],gaps:[]})
  const base:CandidateDetail={candidateId:'source',snapshotId:'snap',candidateToken:'t',currentAttemptId:null,derivedFromCandidateId:null,
    disposition:'available',generationMode:'trial',frozenAt:null,createdBy:'a',createdAt:'',isCurrent:false,content,format:'json'}
  function child(candidateId:string,snapshotId:string):CandidateDetail{
    return {...base,candidateId,snapshotId:'child-'+candidateId,
      sourceTrace:[{chainKind:'perf',stage:'perf_plans',sourceKind:'candidate',candidateId:'source',snapshotId}],
      content:JSON.stringify({cases:[{planId:'p',name:candidateId+'进度',chains:[]}],gaps:[]})}
  }
  const items=[child('旧','expired'),child('新','snap')]
  const list=vi.spyOn(generationCandidatesApi,'list').mockResolvedValue({page:1,total:2,pageSize:4,items})
  vi.spyOn(generationCandidatesApi,'detail').mockImplementation(async(_r,_k,_s,id)=>items.find(x=>x.candidateId===id)!)
  render(<QueryClientProvider client={client}><TestThemeProvider><PerfCandidateView
    content={content} location={{requirementId:'r',stage:'perf_plans',candidate:base,open}}/>
  </TestThemeProvider></QueryClientProvider>)
  expect(list).not.toHaveBeenCalled()
  fireEvent.click(screen.getByText('关联用例'))
  fireEvent.click(await screen.findByText('新进度'))
  expect(screen.queryByText('旧进度')).toBeNull()
  expect(open).toHaveBeenCalledWith({stage:'perf_cases',candidateId:'新',snapshotId:'child-新',itemId:'p'})
  client.clear()
})
