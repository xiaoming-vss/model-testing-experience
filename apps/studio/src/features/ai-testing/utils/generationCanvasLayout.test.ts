import { describe, expect, it } from 'vitest'
import { fitCanvasLayout, itemWidth, positions, stageGap, staggeredExtraWidth, type CanvasFitItem } from './generationCanvasLayout'

// 与画布 buildCanvas 同序的三条链路根节点；功能测试分组的图谱节点在分组右侧。
const roots: CanvasFitItem[] = [
  { id: 'group:requirement_analysis', x: positions.requirement_analysis.x, y: positions.requirement_analysis.y, width: positions.requirement_analysis.width, height: 320, staggered: false },
  { id: 'group:function', x: positions.function.x, y: positions.function.y, width: positions.function.width + stageGap + itemWidth, height: 280, staggered: true },
  { id: 'group:api', x: positions.api.x, y: positions.api.y, width: positions.api.width + staggeredExtraWidth, height: 280, staggered: true },
  { id: 'group:ui', x: positions.ui.x, y: positions.ui.y, width: positions.ui.width + staggeredExtraWidth, height: 280, staggered: true },
]

const rightEdge = (fit: ReturnType<typeof fitCanvasLayout>) =>
  Math.max(...roots.map(item => (fit.x.get(item.id) ?? 0) + item.width))

describe('fitCanvasLayout', () => {
  it('大画布保持原始排版与满缩放', () => {
    const fit = fitCanvasLayout({ width: 1868, height: 1400, items: roots })
    expect(fit.zoom).toBe(1)
    expect(fit.x.get('group:function')).toBe(positions.function.x)
  })

  it('容器变窄后缩放到内容宽度，不再按旧尺寸溢出', () => {
    const fit = fitCanvasLayout({ width: 838, height: 702, items: roots })
    expect(fit.zoom).toBeLessThan(1)
    // 缩放后内容宽度（含左右留白）不超过容器：旧的 fit 结果会把最右分组留在画布外。
    expect(rightEdge(fit) - 35 + 60).toBeLessThanOrEqual(838 / fit.zoom + 0.001)
  })

  it('同一尺寸重复适配得到同一结果，反复 resize 不会继续缩小', () => {
    const first = fitCanvasLayout({ width: 1180, height: 900, items: roots })
    const second = fitCanvasLayout({ width: 1180, height: 900, items: roots })
    expect(second).toEqual(first)
  })

  it('越窄的画布缩放不会变大', () => {
    const widths = [1868, 1440, 1180, 900]
    const zooms = widths.map(width => fitCanvasLayout({ width, height: 900, items: roots }).zoom)
    zooms.slice(1).forEach((zoom, index) => expect(zoom).toBeLessThanOrEqual(zooms[index]))
  })
})
