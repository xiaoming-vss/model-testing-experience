import type { ModuleAgentProgress, ModuleGenerationProgress } from '../api/generationChain.api'

export type PhaseState = 'done' | 'active' | 'pending' | 'failed' | 'canceled'
export type PhaseTone = 'run' | 'review' | 'ok' | 'warn' | 'bad' | 'idle'
export type StagePhase = {
  key: string
  name: string
  meta: string
  state: PhaseState
  tone: PhaseTone
}
export type ModuleSummary = {
  completed: number
  running: number
  pointTotal: number
  caseTotal: number
}

export const moduleStatusLabels: Record<ModuleAgentProgress['status'], string> = {
  queued: '排队中', running: '生成中', repairing: '校验修复中', completed: '已完成', failed: '失败', canceled: '已停止',
}

export function isPointsStage(progress: ModuleGenerationProgress): boolean {
  return progress.stage === 'case_names'
}

export function summarizeModules(modules: ModuleAgentProgress[]): ModuleSummary {
  let completed = 0
  let running = 0
  let pointTotal = 0
  let caseTotal = 0
  for (const module of modules) {
    if (module.status === 'running' || module.status === 'repairing') running += 1
    if (module.status !== 'completed') continue
    completed += 1
    pointTotal += module.pointCount ?? 0
    caseTotal += module.caseCount
  }
  return { completed, running, pointTotal, caseTotal }
}

/** 测试点分组标题形如「对象组 N：A、B」；完整用例模块保留原名称。 */
export function splitModuleTitle(title: string, points: boolean): { name: string; scope: string } {
  if (!points) return { name: title, scope: '' }
  const match = /^([^：:]+)[：:]([\s\S]*)$/.exec(title)
  if (!match) return { name: title, scope: '' }
  return { name: match[1].trim() || title, scope: match[2].trim() }
}

function caseReviewPhase(progress: ModuleGenerationProgress): string | undefined {
  if (progress.stage === 'case_names' || progress.status !== 'merging' || !progress.reviewRound) return
  if (progress.reviewRound > 1) return '复核已修订的验收条件'
  if (progress.issueCount) return `按 ${progress.issueCount} 条意见修订受影响的测试点`
  return '审核模块用例与跨模块一致性'
}

export function aggregateStatusText(progress: ModuleGenerationProgress, points: boolean, running: number): string {
  switch (progress.status) {
    case 'reviewing':
      return (progress.reviewRound ?? 1) > 1 ? `第 ${progress.reviewRound} 轮增量复核` : '正在进行首次全局覆盖与依据审查'
    case 'revising':
      return `正在修订 ${progress.issueCount ?? 0} 条审查意见，保留未受影响内容`
    case 'review_failed':
      return `测试点候选已生成，仍有 ${progress.issueCount ?? 0} 条审查意见待人工核查`
    case 'merging':
      return points ? '正在合并测试点并统一编号' : caseReviewPhase(progress) ?? '正在合并并校验完整用例'
    case 'failed':
      return '生成失败，未发布部分结果'
    case 'canceled':
      return '本次生成已停止'
    case 'completed':
      return points ? '测试点生成及独立复核完成' : '完整用例生成完成'
    default:
      return `${running} 个生成中 · 最多同时 ${progress.concurrency} 个`
  }
}

export function aggregateChip(progress: ModuleGenerationProgress): { label: string; tone: PhaseTone } {
  switch (progress.status) {
    case 'running': return { label: '生成中', tone: 'run' }
    case 'merging':
      if (caseReviewPhase(progress)) {
        return { label: (progress.reviewRound ?? 0) > 1 ? '复核中' : progress.issueCount ? '修订中' : '审核中', tone: 'review' }
      }
      return { label: '合并中', tone: 'run' }
    case 'reviewing': return { label: '依据审查中', tone: 'review' }
    case 'revising': return { label: '修订中', tone: 'review' }
    case 'review_failed': return { label: '待人工核查', tone: 'warn' }
    case 'completed': return { label: '已完成', tone: 'ok' }
    case 'failed': return { label: '生成失败', tone: 'bad' }
    case 'canceled': return { label: '已停止', tone: 'idle' }
  }
}

export function moduleTone(status: ModuleAgentProgress['status']): PhaseTone {
  switch (status) {
    case 'running': return 'run'
    case 'repairing': return 'warn'
    case 'completed': return 'ok'
    case 'failed': return 'bad'
    case 'queued':
    case 'canceled': return 'idle'
  }
}

export function buildStagePhases(progress: ModuleGenerationProgress, summary: ModuleSummary, points: boolean): StagePhase[] {
  const total = progress.modules.length
  const allDone = total > 0 && summary.completed === total
  const stopped = progress.status === 'failed' || progress.status === 'canceled'
  const reviewed = progress.status === 'reviewing' || progress.status === 'revising'
    || progress.status === 'review_failed' || progress.status === 'completed'
  const merged = reviewed || progress.status === 'merging'
  const generationDone = allDone || merged

  const generateState: PhaseState = progress.status === 'running'
    ? 'active'
    : stopped && !generationDone
      ? (progress.status === 'canceled' ? 'canceled' : 'failed')
      : generationDone ? 'done' : 'pending'
  const unit = points ? '组' : '个模块'
  const generateMeta = generateState === 'active'
    ? `${summary.running} 个生成中 · 最多同时 ${progress.concurrency} 个`
    : generateState === 'done'
      ? points ? `${summary.pointTotal} 个测试点初稿` : `${summary.caseTotal} 条用例`
      : generateState === 'pending' ? '等待中' : `${summary.completed}/${total} ${unit}完成`

  const mergeState: PhaseState = progress.status === 'merging'
    ? 'active'
    : reviewed
      ? 'done'
      : stopped && allDone
        ? (progress.status === 'canceled' ? 'canceled' : 'failed')
        : 'pending'
  const mergeMeta = mergeState === 'active' ? (points ? '统一编号中' : caseReviewPhase(progress) ?? '校验中')
    : mergeState === 'done' ? '已完成'
      : mergeState === 'failed' ? '未完成'
        : mergeState === 'canceled' ? '已停止'
          : stopped ? '未执行' : '等待中'

  const phases: StagePhase[] = [
    { key: 'generate', name: points ? '逐组生成' : '逐模块生成', meta: generateMeta, state: generateState, tone: generateState === 'failed' ? 'bad' : 'run' },
    { key: 'merge', name: points ? '合并与编号' : '合并与校验', meta: mergeMeta, state: mergeState, tone: mergeState === 'failed' ? 'bad' : 'run' },
  ]

  if (points) {
    const reviewState: PhaseState = progress.status === 'reviewing' || progress.status === 'revising'
      ? 'active'
      : progress.status === 'review_failed' ? 'failed' : progress.status === 'completed' ? 'done' : 'pending'
    const reviewMeta = reviewState === 'active'
      ? progress.status === 'revising'
        ? `修订 ${progress.issueCount ?? 0} 条审查意见`
        : (progress.reviewRound ?? 1) > 1 ? `第 ${progress.reviewRound} 轮增量复核` : '首次全局覆盖与依据审查'
      : reviewState === 'failed' ? `仍有 ${progress.issueCount ?? 0} 条待人工核查`
        : reviewState === 'done' ? '已通过'
          : stopped ? '未执行' : '等待中'
    phases.push({
      key: 'review', name: '依据审查', meta: reviewMeta, state: reviewState,
      tone: reviewState === 'failed' ? 'warn' : 'review',
    })
  }

  const finalState: PhaseState = progress.status === 'completed' ? 'done' : 'pending'
  const finalMeta = finalState === 'done'
    ? points ? '测试点候选已生成' : '完整用例已生成'
    : stopped ? '未发布'
      : points ? '审查通过后完成'
        : progress.status === 'merging' ? '校验通过后完成' : '待开始'
  phases.push({ key: 'final', name: '完成', meta: finalMeta, state: finalState, tone: 'ok' })

  return phases
}
