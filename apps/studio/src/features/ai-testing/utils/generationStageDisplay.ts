import { formatTime } from '@/utils/format'
import type { GenerationChainStage } from '../api/generationChain.api'

const labels: Record<string, string> = { approved: '已采用', draft: '有候选', invalid: '来源失效', running: '运行中', failed: '执行失败', not_started: '未开始', imported: '已导入' }
export function generationStageLabel(stage: GenerationChainStage) {
  return labels[stage.state] ?? stage.state
}
export function generationFailureMeta(stage: GenerationChainStage) {
  return [
    stage.failureRunId ? `运行 ID：${stage.failureRunId}` : '',
    stage.failedAt ? `失败时间：${formatTime(stage.failedAt)}` : '',
  ].filter(Boolean).join(' · ')
}
export function generationStageClass(stage: GenerationChainStage) {
  if (stage.state === 'running') return 'is-running'
  return ({ running: 'is-running', failed: 'is-failed', imported: 'is-imported', approved: 'is-approved', draft: 'is-draft', invalid: 'is-invalid' } as Record<string, string>)[stage.state] ?? 'is-empty'
}

const preparationLabels = {
  inputs: '正在核对材料与已确认的反馈',
  library: '正在筛查历史用例与已确认规则是否相容',
  planning: '正在规划用例与测试点的对应关系',
  matching: '正在匹配历史用例并核实验收证据',
  recovering: '模型连接异常，正在从已校验的批次恢复',
}
export function preparationLabel(stage: GenerationChainStage) {
  return stage.state === 'running' && stage.casePreparation
    ? preparationLabels[stage.casePreparation.phase] : undefined
}
