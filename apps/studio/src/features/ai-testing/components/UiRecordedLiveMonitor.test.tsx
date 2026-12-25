import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { UiRecordedLiveMonitor } from './UiRecordedLiveMonitor'

const openEventStreamMock = vi.fn()

vi.mock('@/shared/api/request', () => ({
  openEventStream: (...args: unknown[]) => openEventStreamMock(...args),
}))

function createSseStream() {
  const encoder = new TextEncoder()
  let controllerRef: ReadableStreamDefaultController<Uint8Array> | null = null
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      controllerRef = controller
    },
  })
  return {
    response: new Response(stream, {
      status: 200,
      headers: { 'Content-Type': 'text/event-stream' },
    }),
    push(event: string, data: unknown) {
      controllerRef?.enqueue(encoder.encode(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`))
    },
    close() {
      controllerRef?.close()
    },
  }
}

describe('UiRecordedLiveMonitor', () => {
  afterEach(() => {
    openEventStreamMock.mockReset()
  })

  it('renders live CDP frames, locator highlight box, masked step values, toggles and completion', async () => {
    const sse = createSseStream()
    openEventStreamMock.mockResolvedValueOnce(sse.response)
    const onCompleted = vi.fn()

    render(
      <UiRecordedLiveMonitor
        requirementId="req-1"
        attemptId="att-1"
        onCompleted={onCompleted}
      />,
    )

    await waitFor(() => expect(openEventStreamMock).toHaveBeenCalledTimes(1))
    expect(openEventStreamMock.mock.calls[0][0]).toContain(
      '/v1/requirements/req-1/generation/ui/recorded-runs/att-1/live-stream',
    )

    act(() => {
      sse.push('snapshot', {
        attemptId: 'att-1',
        active: true,
        phase: 'exploring',
        caseIndex: 1,
        totalCases: 2,
        functionCaseId: 'fc-1',
        functionCaseTitle: '校验自动AI标注说明',
        repairRound: 0,
        currentUrl: 'https://test.example.com/tasks/368',
        viewport: { width: 1280, height: 720 },
        activeStep: null,
        steps: [],
        frame: {
          mime: 'image/jpeg',
          data: 'ZmFrZQ==',
          width: 1280,
          height: 720,
          deviceWidth: 1280,
          deviceHeight: 720,
          currentUrl: 'https://test.example.com/tasks/368',
        },
      })
    })

    const img = await screen.findByAltText('实时浏览器画面')
    expect(img).toHaveAttribute('src', 'data:image/jpeg;base64,ZmFrZQ==')
    expect(screen.getByText('AI 探索录制')).toBeInTheDocument()
    expect(screen.getByText(/用例 1\/2 · 校验自动AI标注说明/)).toBeInTheDocument()

    act(() => {
      sse.push('step', {
        phase: 'exploring',
        functionCaseId: 'fc-1',
        stepOrder: 4,
        stepName: '输入密码',
        keyword: 'input',
        locatorType: 'placeholder',
        locatorValue: '请输入密码',
        displayValue: 'plain-secret',
        status: 'running',
        box: { x: 128, y: 144, width: 256, height: 72 },
        viewport: { width: 1280, height: 720 },
        masked: true,
      })
    })

    const overlay = await screen.findByLabelText('当前定位高亮框')
    const boxEl = overlay.firstElementChild as HTMLElement
    expect(boxEl.style.left).toBe('10%')
    expect(boxEl.style.top).toBe('20%')
    expect(boxEl.style.width).toBe('20%')
    expect(boxEl.style.height).toBe('10%')
    expect(screen.getByText(/值: ••••/)).toBeInTheDocument()
    expect(screen.queryByText(/plain-secret/)).not.toBeInTheDocument()

    // Toggle overlay off and back on
    fireEvent.click(screen.getByRole('button', { name: /隐藏叠加层/ }))
    expect(screen.queryByLabelText('当前定位高亮框')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /显示叠加层/ }))
    expect(screen.getByLabelText('当前定位高亮框')).toBeInTheDocument()

    // Pause freezes BOTH incoming frame AND activeStep highlight box until resumed
    fireEvent.click(screen.getByRole('button', { name: /暂停画面/ }))
    await act(async () => {
      sse.push('frame', {
        mime: 'image/jpeg',
        data: 'bmV3ZnJhbWU=',
        width: 1280,
        height: 720,
        deviceWidth: 1280,
        deviceHeight: 720,
      })
      sse.push('step', {
        phase: 'exploring',
        functionCaseId: 'fc-1',
        repairRound: 1,
        stepOrder: 4,
        stepName: '修复后点击',
        keyword: 'click',
        status: 'running',
        box: { x: 640, y: 360, width: 128, height: 72 },
        viewport: { width: 1280, height: 720 },
      })
      await new Promise(resolve => setTimeout(resolve, 20))
    })
    expect(screen.getByAltText('实时浏览器画面')).toHaveAttribute(
      'src',
      'data:image/jpeg;base64,ZmFrZQ==',
    )
    expect((screen.getByLabelText('当前定位高亮框').firstElementChild as HTMLElement).style.left).toBe('10%')
    fireEvent.click(screen.getByRole('button', { name: /恢复画面/ }))
    await waitFor(() => {
      expect(screen.getByAltText('实时浏览器画面')).toHaveAttribute(
        'src',
        'data:image/jpeg;base64,bmV3ZnJhbWU=',
      )
      expect((screen.getByLabelText('当前定位高亮框').firstElementChild as HTMLElement).style.left).toBe('50%')
    })

    // Replay phase + completion callback
    act(() => {
      sse.push('phase', {
        phase: 'replaying',
        caseIndex: 1,
        totalCases: 2,
        functionCaseId: 'fc-1',
        functionCaseTitle: '校验自动AI标注说明',
        repairRound: 0,
      })
      sse.push('completed', { attemptId: 'att-1', status: 'success' })
    })

    await waitFor(() => expect(onCompleted).toHaveBeenCalledTimes(1))
    expect(screen.getByText('独立回放验证')).toBeInTheDocument()
    sse.close()
  })

  it('degrades cleanly when SSE endpoint returns 503', async () => {
    openEventStreamMock.mockResolvedValueOnce(new Response(null, { status: 503 }))
    render(<UiRecordedLiveMonitor requirementId="req-1" attemptId="att-503" />)
    await waitFor(() =>
      expect(screen.getAllByText(/实时画面暂不可用/).length).toBeGreaterThan(0),
    )
  })
})
