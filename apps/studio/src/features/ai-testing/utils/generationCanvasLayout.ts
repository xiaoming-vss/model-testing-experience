import type { GenerationChainKind } from '../api/generationChain.api'

/**
 * 需求生成画布的横向排版、线束避障路径与适配几何。
 *
 * 节点位置、分组宽度、跨泳道避障曲线和缩放都在这里定义，画布组件只负责把结果写回 React Flow；
 * 容器尺寸变化时用同一套公式重新适配，避免窗口缩放后旧缩放把节点挤出画布。
 */
export const documentPosition = { x: 35, y: -228 }
export const riskPosition = { x: 620, y: 522 }
export const positions: Record<GenerationChainKind, { x: number; y: number; width: number }> = {
  requirement_analysis: { x: 360, y: -28, width: 560 },
  function: { x: 1130, y: -228, width: 600 },
  api: { x: 1540, y: 122, width: 504 },
  ui: { x: 1230, y: 502, width: 504 },
  perf: { x: 1610, y: 902, width: 504 },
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
export const historyInputHandle = 'history-input'
// API / UI / 性能三阶段链路外框向右加宽、向下加高，阶段卡片交错排布。
const staggeredKinds = new Set<GenerationChainKind>(['api', 'ui', 'perf'])
export const staggeredExtraWidth = 96
export const staggeredGroupHeight = 280
export const compactGroupHeight = 144
export const functionGroupHeight = 280
export const isStaggered = (kind: GenerationChainKind) => staggeredKinds.has(kind)

export type CanvasEdgeRoute =
  | 'document-branch'
  | 'material-function'
  | 'profile'
  | 'history-input'
  | 'profile-api'
  | 'profile-ui'
  | 'profile-perf'

export type EdgeEndpoints = { sourceX: number; sourceY: number; targetX: number; targetY: number }

/**
 * 计算避障柔弧线束的 SVG 路径；坐标异常或反向拖拽时返回 null，交由默认贝塞尔曲线兜底。
 */
export function resolveCanvasEdgePath(route: CanvasEdgeRoute, { sourceX, sourceY, targetX, targetY }: EdgeEndpoints): string | null {
  const dx = targetX - sourceX
  const dy = targetY - sourceY
  switch (route) {
    case 'document-branch': {
      // 需求文档底部垂落后向右侧舒展，材料梳理与需求评审上下分流不交叉。
      if (dx <= 0 || dy <= 0) return null
      const c2Ratio = dy > 260 ? 0.2 : 0.3
      return `M ${sourceX} ${sourceY} C ${sourceX} ${sourceY + dy * 0.7} ${sourceX + dx * c2Ratio} ${targetY} ${targetX} ${targetY}`
    }
    case 'material-function': {
      // 材料梳理顶部起飞，沿上方净空走廊弧入测试范围规划，绕开历史需求关联卡片。
      if (dx <= 0 || dy >= 0) return null
      const liftY = targetY + Math.min(24, -dy * 0.12)
      return `M ${sourceX} ${sourceY} C ${sourceX} ${liftY} ${sourceX + dx * 0.27} ${targetY} ${targetX} ${targetY}`
    }
    case 'profile': {
      // 材料梳理右侧顺滑下弯接入仓库画像顶部端口，避免挤占评审与画像间隙。
      if (dx <= 0 || dy <= 0) return null
      return `M ${sourceX} ${sourceY} C ${sourceX + dx * 0.64} ${sourceY} ${targetX} ${sourceY + dy * 0.26} ${targetX} ${targetY}`
    }
    case 'history-input': {
      // 历史用例核验在测试点下方平推后上扬接入完整用例底部，不与主链左入口重叠。
      if (dx <= 0 || dy >= 0) return null
      return `M ${sourceX} ${sourceY} C ${sourceX + dx * 0.69} ${sourceY} ${targetX} ${sourceY + dy * 0.13} ${targetX} ${targetY}`
    }
    case 'profile-api': {
      // 仓库画像右侧轻拱弧连接 API，避免长距死直线生硬并与上方拱桥呼应。
      if (dx <= 0) return null
      const lift = Math.min(72, Math.max(36, dx * 0.072))
      return `M ${sourceX} ${sourceY} C ${sourceX + dx * 0.29} ${sourceY - lift} ${targetX - dx * 0.29} ${targetY - lift} ${targetX} ${targetY}`
    }
    case 'profile-ui': {
      // 仓库画像底部外弧（始终位于性能内弧上方），C1 连续平滑接入 UI 首阶段。
      if (dx <= 0 || dy <= 0) return null
      const c2x = sourceX + dx * 0.367
      const c2y = sourceY + dy * 0.229
      const mx = sourceX + dx * 0.636
      const my = sourceY + dy * 0.485
      return `M ${sourceX} ${sourceY} C ${sourceX} ${sourceY + dy * 0.223} ${c2x} ${c2y} ${mx} ${my} C ${mx + (mx - c2x) * 0.6} ${my + (my - c2y) * 0.6} ${targetX - dx * 0.191} ${targetY} ${targetX} ${targetY}`
    }
    case 'profile-perf': {
      // 仓库画像底部内弧（严格嵌套在 UI 外弧之下），在代码风险与 UI 分组间走廊下探接入性能首阶段。
      if (dx <= 0 || dy <= 0) return null
      const c2x = sourceX + dx * 0.31
      const c2y = sourceY + dy * 0.186
      const mx = sourceX + dx * 0.378
      const my = sourceY + dy * 0.507
      return `M ${sourceX} ${sourceY} C ${sourceX} ${sourceY + dy * 0.21} ${c2x} ${c2y} ${mx} ${my} C ${mx + (mx - c2x) * 0.85} ${my + (my - c2y) * 0.85} ${targetX - dx * 0.47} ${targetY} ${targetX} ${targetY}`
    }
  }
}

export type CanvasFitItem = { id: string; x: number; y: number; width: number; height: number; staggered: boolean }
export type CanvasFit = { x: Map<string, number>; zoom: number; centerX: number; centerY: number }

/**
 * 按容器尺寸换算节点横向间距、初始缩放与中心点。
 *
 * 交错排布的分组只扩展外框，横向位置仍按扩展前的宽度计算；spacing 下限保留 0.85，
 * 确保需求分析与功能测试在任何视口宽度下都不会横向相撞，其余交由缩放收进视口。
 */
export function fitCanvasLayout({ width, height, items }: { width: number; height: number; items: CanvasFitItem[] }): CanvasFit {
  if (!items.length) return { x: new Map(), zoom: 1, centerX: 0, centerY: 0 }
  const spacing = Math.max(0.85, Math.min(1, ...items.filter(item => item.x > 35)
    .map(item => (width - 95 - item.width + (item.staggered ? staggeredExtraWidth : 0)) / (item.x - 35))))
  const x = new Map(items.map(item => [item.id, 35 + (item.x - 35) * spacing]))
  const right = Math.max(35, ...items.map(item => (x.get(item.id) ?? 35) + item.width))
  const top = Math.min(...items.map(item => item.y))
  const bottom = Math.max(...items.map(item => item.y + item.height))
  const zoom = Math.max(0.3, Math.min(1, width / Math.max(right - 35 + 60, 1), height / (bottom - top + 60)))
  const halfHeight = height / (2 * zoom) - 30
  const centerY = bottom - top <= halfHeight * 2 ? Math.min(top + halfHeight, Math.max(bottom - halfHeight, (top + bottom) / 2)) : (top + bottom) / 2
  return { x, zoom, centerX: (35 + right) / 2, centerY }
}
