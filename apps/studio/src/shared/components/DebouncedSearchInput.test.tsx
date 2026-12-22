import { StrictMode } from 'react'
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { DebouncedSearchInput } from './DebouncedSearchInput'

afterEach(() => {
  cleanup()
  vi.useRealTimers()
})

it('does not commit the initial empty value and debounces typed input', () => {
  vi.useFakeTimers()
  const onCommit = vi.fn()
  render(<StrictMode><DebouncedSearchInput ariaLabel="搜索用例" placeholder="搜索" className="test-search" onCommit={onCommit} /></StrictMode>)

  act(() => vi.advanceTimersByTime(400))
  expect(onCommit).not.toHaveBeenCalled()

  fireEvent.change(screen.getByLabelText('搜索用例'), { target: { value: '登录' } })
  act(() => vi.advanceTimersByTime(400))
  expect(onCommit).toHaveBeenCalledWith('登录')
})

it('cancels pending input on external reset without committing another search', () => {
  vi.useFakeTimers()
  const onCommit = vi.fn()
  const input = (resetKey: number) => <DebouncedSearchInput ariaLabel="搜索" placeholder="搜索" className="" resetKey={resetKey} onCommit={onCommit} />
  const { rerender } = render(input(0))
  fireEvent.change(screen.getByLabelText('搜索'), { target: { value: '旧条件' } })
  rerender(input(1))
  expect(screen.getByLabelText('搜索')).toHaveValue('')
  act(() => vi.advanceTimersByTime(400))
  expect(onCommit).not.toHaveBeenCalled()
  fireEvent.change(screen.getByLabelText('搜索'), { target: { value: '新条件' } })
  fireEvent.change(screen.getByLabelText('搜索'), { target: { value: '' } })
  act(() => vi.advanceTimersByTime(400))
  expect(onCommit).toHaveBeenCalledWith('')
})
