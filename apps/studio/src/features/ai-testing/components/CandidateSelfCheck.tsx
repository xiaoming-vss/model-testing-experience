import type { AgentCheck } from '../api/generationCandidates.contract'

const status = {
  unchecked: '待重新自检', ask_user: '等待用户回答', investigate: '待查证', upstream: '待上游处理',
  ready: '可继续优化', user_decision: '待用户决定', limit: '已达三轮上限', revised: '已生成修订版',
}
const origins = { user_relay: '用户转述', document: '文档', code: '源码', history: '历史记录', inference: '模型推断' }
const routes = { material: '材料整理', scope: '范围分析', current: '本阶段' }

export function CandidateSelfCheck({ check }: { check: AgentCheck }) {
  const answered = new Map(check.answers.map(answer => [answer.id, answer]))
  const pending = check.questions.filter(q => !answered.has(q.id)).length
  return <details className="mb-2 max-h-48 shrink-0 overflow-auto rounded-lg border border-slate-200 px-3 py-2 text-sm">
    <summary className="cursor-pointer font-medium">
      外部 Agent 自检 · {check.round ? `第 ${check.round} 轮修订` : '初始版'} · {status[check.state]}
      {pending ? ` · ${pending} 项待答` : ''}
    </summary>
    <div className="mt-2 space-y-2 break-words">
      <p>此记录仅供参考，采用由用户决定。</p>
      {check.summary && <p>{check.summary}</p>}
      {check.suggestion && <p>修改建议 · {check.suggestion}</p>}
      {check.questions.map(q => {
        const answer = answered.get(q.id)
        return <div key={q.id} className="border-t border-slate-200 pt-2">
          <p>{q.critical && <strong>关键问题 · </strong>}{routes[q.route]} · {q.location} · {q.question}</p>
          {answer ? <><p>{origins[answer.source]} · {answer.answer}</p><p>依据 · {answer.evidence}</p></> : <p>待回答</p>}
        </div>
      })}
      {check.parentId && <p>原候选 · {check.parentId}</p>}
      {check.childId && <p>修订候选 · {check.childId}</p>}
    </div>
  </details>
}
