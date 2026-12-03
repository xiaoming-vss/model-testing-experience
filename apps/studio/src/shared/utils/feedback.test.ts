import { beforeEach, describe, expect, it, vi } from 'vitest'

const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn() }))
const channel = vi.hoisted(() => ({ open: vi.fn(), loading: vi.fn(), destroy: vi.fn() }))

vi.mock('./toast', () => ({ notify: toast }))
vi.mock('./feedbackChannel', () => ({
  bindFeedbackMessage: vi.fn(),
  getFeedbackMessage: () => channel,
}))

import { message } from './feedback'

beforeEach(() => { vi.clearAllMocks() })

describe('feedback message adapter', () => {
  it('renders legacy success text through the global toast', () => {
    message.success('已保存')

    expect(toast.success).toHaveBeenCalledWith({ title: '已保存', duration: undefined, key: undefined, onClose: undefined })
  })

  it('keeps the operation title and detail for failures', () => {
    message.error({ key: 'load', content: '加载失败', duration: 2 })

    expect(toast.error).toHaveBeenCalledWith({
      title: '操作未完成',
      description: '加载失败',
      duration: 2,
      key: 'load',
      onClose: undefined,
    })
  })

  it('returns the original dismissal handle and preserves numeric keys', () => {
    const close = Object.assign(vi.fn(), { then: vi.fn() })
    toast.success.mockReturnValueOnce(close)

    expect(message.success({ content: '已保存', key: 1 })).toBe(close)
    expect(toast.success).toHaveBeenCalledWith(expect.objectContaining({ key: 1 }))
  })

  it('leaves raw open, loading and destroy on the antd channel', () => {
    message.open({ content: '自定义内容' })
    message.loading('加载中')
    message.destroy('load')

    expect(channel.open).toHaveBeenCalledWith({ content: '自定义内容' })
    expect(channel.loading).toHaveBeenCalledWith('加载中')
    expect(channel.destroy).toHaveBeenCalledWith('load')
  })
})
