import type { GenerationChainKind } from '../api/generationChain.api'

/**
 * 需求生成画布的横向排版与适配几何。
 *
 * 节点位置、分组宽度和缩放都在这里定义，画布组件只负责把结果写回 React Flow；
 * 容器尺寸变化时用同一套公式重新适配，避免窗口缩放后旧缩放把节点挤出画布。
 */
export const positions: Record<GenerationChainKind, { x: number; y: number; width: number }> = {
  requirement_analysis: { x: 375, y: 211, width: 560 }, function: { x: 1050, y: -228, width: 600 },
  api: { x: 1100, y: 286, width: 504 }, ui: { x: 1095, y: 652, width: 504 },
}
export const stageInset = 20
export const stageGap = 40
export const functionStageInset = 40
export const functionStageGap = 60
export const stageTop = 44
export const stageBottom = 176
export const itemWidth = 126
// 需求分析使用两行：材料整理、历史需求关联在上，需求评审、仓库画像在下。
export const analysisGroupSize = { width: 560, height: 320 }
export const analysisStagePositions: Record<string, { x: number; y: number }> = {
  extracting_text: { x: 40, y: 48 },
  historical_requirement_relations: { x: 370, y: 48 },
  requirement_review: { x: 40, y: 176 },
}
export const profilePosition = { x: 250, y: 196 }
// API / UI 三阶段链路外框向右加宽、向下加高，阶段卡片交错排布。
const staggeredKinds = new Set<GenerationChainKind>(['api', 'ui'])
export const staggeredExtraWidth = 96
export const staggeredGroupHeight = 280
export const compactGroupHeight = 144
export const functionGroupHeight = 280
export const isStaggered = (kind: GenerationChainKind) => staggeredKinds.has(kind)

export type CanvasFitItem = { id: string; x: number; y: number; width: number; height: number; staggered: boolean }
export type CanvasFit = { x: Map<string, number>; zoom: number; centerX: number; centerY: number }

/**
 * 按容器尺寸换算节点横向间距、初始缩放与中心点。
 *
 * 交错排布的分组只扩展外框，横向位置仍按扩展前的宽度计算；高度不足时把整张图收进
 * 视口，避免右上角的功能测试被裁掉，大画布则保留原来的视觉中心。
 */
export function fitCanvasLayout({ width, height, items }: { width: number; height: number; items: CanvasFitItem[] }): CanvasFit {
  if (!items.length) return { x: new Map(), zoom: 1, centerX: 0, centerY: 0 }
  const spacing = Math.max(0.62, Math.min(1, ...items.filter(item => item.x > 35)
    .map(item => (width - 95 - item.width + (item.staggered ? staggeredExtraWidth : 0)) / (item.x - 35))))
  const x = new Map(items.map(item => [item.id, 35 + (item.x - 35) * spacing]))
  const right = Math.max(35, ...items.map(item => (x.get(item.id) ?? 35) + item.width))
  const top = Math.min(...items.map(item => item.y))
  const bottom = Math.max(...items.map(item => item.y + item.height))
  const zoom = Math.max(0.5, Math.min(1, width / Math.max(right - 35 + 60, 1), height / (bottom - top + 60)))
  const halfHeight = height / (2 * zoom) - 30
  const centerY = bottom - top <= halfHeight * 2 ? Math.min(top + halfHeight, Math.max(bottom - halfHeight, 390)) : (top + bottom) / 2
  return { x, zoom, centerX: (35 + right) / 2, centerY }
}
