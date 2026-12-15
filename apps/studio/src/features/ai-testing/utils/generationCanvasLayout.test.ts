import { describe, expect, it } from 'vitest'
import {
  documentPosition, fitCanvasLayout, itemWidth, positions, resolveCanvasEdgePath, riskPosition,
  stageGap, staggeredExtraWidth, type CanvasFitItem,
} from './generationCanvasLayout'

// 与画布 buildCanvas 同序的全部根节点；功能测试分组的图谱节点在分组右侧。
const roots: CanvasFitItem[] = [
  { id: 'document', x: documentPosition.x, y: documentPosition.y, width: 184, height: 84, staggered: false },
  { id: 'risk', x: riskPosition.x, y: riskPosition.y, width: 300, height: 112, staggered: false },
  { id: 'group:requirement_analysis', x: positions.requirement_analysis.x, y: positions.requirement_analysis.y, width: positions.requirement_analysis.width, height: 320, staggered: false },
  { id: 'group:function', x: positions.function.x, y: positions.function.y, width: positions.function.width + stageGap + itemWidth, height: 280, staggered: false },
  { id: 'group:api', x: positions.api.x, y: positions.api.y, width: positions.api.width + staggeredExtraWidth, height: 280, staggered: true },
  { id: 'group:ui', x: positions.ui.x, y: positions.ui.y, width: positions.ui.width + staggeredExtraWidth, height: 280, staggered: true },
  { id: 'group:perf', x: positions.perf.x, y: positions.perf.y, width: positions.perf.width + staggeredExtraWidth, height: 280, staggered: true },
]

const rightEdge = (fit: ReturnType<typeof fitCanvasLayout>) =>
  Math.max(...roots.map(item => (fit.x.get(item.id) ?? 0) + item.width))

describe('fitCanvasLayout', () => {
  it('大画布保持原始排版与满缩放', () => {
    const fit = fitCanvasLayout({ width: 2300, height: 1500, items: roots })
    expect(fit.zoom).toBe(1)
    expect(fit.x.get('group:function')).toBe(positions.function.x)
    expect(fit.x.get('group:perf')).toBe(positions.perf.x)
  })

  it('容器变窄后缩放到内容宽度，且任意视口下顶层分组互不重叠', () => {
    const fit = fitCanvasLayout({ width: 838, height: 702, items: roots })
    expect(fit.zoom).toBeLessThan(1)
    expect(rightEdge(fit) - 35 + 60).toBeLessThanOrEqual(838 / fit.zoom + 0.001)
    const analysisRight = (fit.x.get('group:requirement_analysis') ?? 0) + positions.requirement_analysis.width
    const functionLeft = fit.x.get('group:function') ?? 0
    expect(functionLeft).toBeGreaterThan(analysisRight)
  })

  it('同一尺寸重复适配得到同一结果，反复 resize 不会继续缩小', () => {
    const first = fitCanvasLayout({ width: 1180, height: 900, items: roots })
    const second = fitCanvasLayout({ width: 1180, height: 900, items: roots })
    expect(second).toEqual(first)
  })

  it('越窄的画布缩放不会变大', () => {
    const widths = [2300, 1680, 1180, 900]
    const zooms = widths.map(width => fitCanvasLayout({ width, height: 900, items: roots }).zoom)
    zooms.slice(1).forEach((zoom, index) => expect(zoom).toBeLessThanOrEqual(zooms[index]))
  })
})

describe('resolveCanvasEdgePath', () => {
  it('为所有跨泳道与避障线束生成有效曲线，反向坐标回退为 null', () => {
    expect(resolveCanvasEdgePath('document-branch', { sourceX: 127, sourceY: -144, targetX: 400, targetY: 62 })).toMatch(/^M 127 -144 C /)
    expect(resolveCanvasEdgePath('material-function', { sourceX: 463, sourceY: 20, targetX: 1170, targetY: -142 })).toMatch(/^M 463 20 C /)
    expect(resolveCanvasEdgePath('profile', { sourceX: 526, sourceY: 62, targetX: 673, targetY: 168 })).toMatch(/^M 526 62 C /)
    expect(resolveCanvasEdgePath('history-input', { sourceX: 1296, sourceY: -10, targetX: 1605, targetY: -100 })).toMatch(/^M 1296 -10 C /)
    expect(resolveCanvasEdgePath('profile-ui', { sourceX: 673, sourceY: 256, targetX: 1250, targetY: 588 })).toMatch(/^M 673 256 C .* C /)
    expect(resolveCanvasEdgePath('profile-perf', { sourceX: 673, sourceY: 256, targetX: 1630, targetY: 988 })).toMatch(/^M 673 256 C .* C /)
    expect(resolveCanvasEdgePath('material-function', { sourceX: 500, sourceY: 20, targetX: 400, targetY: -100 })).toBeNull()
    expect(resolveCanvasEdgePath('profile-api', { sourceX: 800, sourceY: 212, targetX: 700, targetY: 208 })).toBeNull()
  })

  it('仓库画像到 API 的长连线带柔和上拱弧度，不退化为死直线', () => {
    const path = resolveCanvasEdgePath('profile-api', { sourceX: 736, sourceY: 212, targetX: 1560, targetY: 208 })
    expect(path).not.toBeNull()
    const match = path?.match(/^M [\d.-]+ [\d.-]+ C [\d.-]+ ([\d.-]+) [\d.-]+ ([\d.-]+)/)
    expect(match).not.toBeNull()
    expect(Number(match?.[1])).toBeLessThan(212 - 35)
    expect(Number(match?.[2])).toBeLessThan(208 - 35)
  })
})
