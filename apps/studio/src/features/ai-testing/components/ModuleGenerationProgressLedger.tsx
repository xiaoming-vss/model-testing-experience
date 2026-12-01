import type { ModuleAgentProgress } from '../api/generationChain.api'
import { ModuleProgressRow } from './ModuleProgressRow'

export function ModuleGenerationProgressLedger({ modules, points }: { modules: ModuleAgentProgress[]; points: boolean }) {
  return (
    <div>
      <div aria-hidden className="grid grid-cols-[minmax(0,1fr)_124px_96px_64px] gap-x-3 border-b border-[var(--app-list-row-border)] pb-1.5 text-[12px] leading-[1.4] text-[var(--app-surface-text-muted)] max-narrow-sm:hidden">
        <span>{points ? '对象组' : '模块'}</span>
        <span>状态</span>
        <span>{points ? '测试点（初稿）' : '用例（初稿）'}</span>
        <span className="text-end">耗时</span>
      </div>
      <ul aria-label="模块子任务" className="m-0 list-none p-0">
        {modules.map(module => <ModuleProgressRow key={module.id} module={module} points={points} />)}
      </ul>
    </div>
  )
}
