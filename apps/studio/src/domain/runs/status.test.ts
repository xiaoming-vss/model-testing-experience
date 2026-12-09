import { describe, expect, it } from 'vitest'
import { isRunPollingStatus, runStatusMeta } from './status'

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

  // API 测试与 UI 测试的工作台以前各有一份 getExecutionStatusMeta；合到这里以后文案只能有一份。
  it('同一词表只产出一套标签', () => {
    expect(['pending', 'queued', 'claimed', 'running', 'stopping', 'success', 'failed', 'error', 'canceled', 'skipped'].map((status) => runStatusMeta(status).label))
      .toEqual(['待执行', '排队中', '已领取', '执行中', '停止中', '成功', '失败', '异常', '已取消', '已跳过'])
  })

  // claimed 表示 worker 已经领到任务，属于执行中（processing），不能像旧 API 副本那样并进「等待中」。
  it('claimed 按已领取展示，与排队等待分开', () => {
    expect(runStatusMeta('claimed')).toMatchObject({ value: 'claimed', label: '已领取', color: 'cyan', tone: 'processing' })
    expect(runStatusMeta('claimed').label).not.toBe(runStatusMeta('queued').label)
    expect(runStatusMeta('queued').tone).toBe('processing')
  })

  it('没有状态时显示占位符，后端新增的未知状态原样透出', () => {
    expect(runStatusMeta(undefined).label).toBe('-')
    expect(runStatusMeta('').label).toBe('-')
    expect(runStatusMeta('paused')).toMatchObject({ label: 'paused', tone: 'muted' })
  })
})
