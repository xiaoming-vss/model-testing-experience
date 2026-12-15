import type { GenerationChainStage } from '../api/generationChain.api'
import type { InterfaceConfigCurrent } from '../api/interfaceConfig.api'
import type { RequirementRepositoryProfileWorkspace } from '../hooks/useRequirementRepositoryProfileWorkspace'
import { getRunPipelineModel } from './runPipeline'

export type ProfileStatusBadge = {
  shortLabel: string
  running: boolean
  statusClass: string
  statusLabel: string
  versionLabel?: string
  meta: string
}

export type MatchStatusBadge = {
  shortLabel: string
  chipLabel: string
  running: boolean
}

export function deriveProfileStatusBadge(profileWorkspace: RequirementRepositoryProfileWorkspace): ProfileStatusBadge {
  const model = profileWorkspace.latestRun ? getRunPipelineModel(profileWorkspace.latestRun) : undefined
  const latestCandidate = profileWorkspace.latestProfileView
  const running = model?.statusTone === 'processing'
  const adoptedId = profileWorkspace.currentProfile?.candidateId
  const adoptedView = adoptedId
    ? profileWorkspace.candidateViews.find(item => item.candidateId === adoptedId)
      ?? (profileWorkspace.selectedProfileView?.candidateId === adoptedId ? profileWorkspace.selectedProfileView : undefined)
    : undefined
  const repoCount = adoptedView?.profile?.repositories.length
    ?? latestCandidate?.profile?.repositories.length
    ?? null

  if (running) {
    return {
      shortLabel: '运行中',
      running: true,
      statusClass: 'is-running',
      statusLabel: '运行中',
      versionLabel: latestCandidate?.label,
      meta: repoCount != null ? `${repoCount} 个仓库` : '分析中',
    }
  }
  if (model?.statusTone === 'error') {
    return {
      shortLabel: '失败',
      running: false,
      statusClass: 'is-failed',
      statusLabel: '执行失败',
      versionLabel: latestCandidate?.label,
      meta: repoCount != null ? `${repoCount} 个仓库` : '暂无画像',
    }
  }
  if (profileWorkspace.profileCandidateMode && adoptedId) {
    return {
      shortLabel: repoCount != null ? `${repoCount} 仓` : '已采用',
      running: false,
      statusClass: 'is-approved',
      statusLabel: '已采用',
      versionLabel: adoptedView?.label ?? latestCandidate?.label,
      meta: repoCount != null ? `${repoCount} 个仓库` : '已采用画像',
    }
  }
  if (profileWorkspace.profileCandidateMode && latestCandidate) {
    return {
      shortLabel: '待采用',
      running: false,
      statusClass: 'is-muted',
      statusLabel: '待采用',
      versionLabel: latestCandidate.label,
      meta: repoCount != null ? `${repoCount} 个仓库` : '暂无画像',
    }
  }
  if (latestCandidate) {
    return {
      shortLabel: repoCount != null ? `${repoCount} 仓` : '已生成',
      running: false,
      statusClass: 'is-approved',
      statusLabel: '已生成',
      versionLabel: latestCandidate.label,
      meta: repoCount != null ? `${repoCount} 个仓库` : '暂无画像',
    }
  }
  return {
    shortLabel: '未运行',
    running: false,
    statusClass: 'is-empty',
    statusLabel: '未运行',
    meta: '暂无画像',
  }
}

export function deriveMatchStatusBadge(
  stage: GenerationChainStage | undefined,
  currentSlot?: InterfaceConfigCurrent | null,
): MatchStatusBadge {
  const slotCount = currentSlot?.candidateId && currentSlot.interfaceConfig
    ? currentSlot.interfaceConfig.items.length
    : null
  const stageCount = typeof stage?.interfaceCount === 'number' && Number.isSafeInteger(stage.interfaceCount)
    ? stage.interfaceCount
    : null
  const interfaceCount = slotCount ?? stageCount
  const running = Boolean(currentSlot?.active || stage?.state === 'running')

  if (running) {
    return {
      shortLabel: '匹配中',
      chipLabel: '匹配中…',
      running: true,
    }
  }
  if (currentSlot?.candidateId || stage?.state === 'approved' || stage?.state === 'imported') {
    return {
      shortLabel: interfaceCount != null ? `${interfaceCount} 接口` : '已采用',
      chipLabel: interfaceCount != null ? `接口清单 ${interfaceCount} · 管理` : '接口清单 · 管理',
      running: false,
    }
  }
  if (stage?.state === 'draft') {
    return {
      shortLabel: '待采用',
      chipLabel: '接口待采用 · 管理',
      running: false,
    }
  }
  if (stage?.state === 'failed') {
    return {
      shortLabel: '失败',
      chipLabel: '配置接口',
      running: false,
    }
  }
  return {
    shortLabel: '未配置',
    chipLabel: '配置接口',
    running: false,
  }
}
