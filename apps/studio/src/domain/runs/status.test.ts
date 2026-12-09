import { describe, expect, it } from 'vitest'
import { isRunPollingStatus } from './status'

describe('run 状态词表', () => {
  it('排队、已领取、执行中、停止中都是非终态，页面要继续轮询', () => {
    for (const status of ['pending', 'queued', 'claimed', 'running', 'stopping']) {
      expect(isRunPollingStatus(status)).toBe(true)
    }
  })

  it('终态与只有 AI 任务使用的 waiting_review 不在轮询范围', () => {
    for (const status of ['success', 'failed', 'error', 'canceled', 'skipped', 'draft', 'waiting_review', '', undefined]) {
      expect(isRunPollingStatus(status)).toBe(false)
    }
  })
})
