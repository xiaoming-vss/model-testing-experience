import { describe, expect, it } from 'vitest'
import revisionModuleCss from './generation-chain.module.css?raw'
describe('运行结果弹框布局', () => {
  it('产物弹窗只保留统一高度，不保留被覆盖的 820px 或 API 自适应例外', () => {
    expect(revisionModuleCss).toContain('height: min(94dvh, 1200px)')
    expect(revisionModuleCss).not.toContain('height: min(820px')
    expect(revisionModuleCss).not.toMatch(/is-api-cases[\s\S]{0,200}height:\s*auto/)
  })
})
