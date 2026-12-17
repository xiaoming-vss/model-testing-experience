import { fireEvent, render, screen } from '@testing-library/react'
import { expect, it } from 'vitest'
import { CandidateSelfCheck } from './CandidateSelfCheck'

it('shows pending critical questions and distinguishes inference from relayed user answers', () => {
  render(<CandidateSelfCheck check={{
    candidateId: 'C', snapshotId: 'S', round: 1, state: 'ask_user', summary: '范围待确认', suggestion: null,
    parentId: 'P', childId: null,
    questions: ['a', 'b', 'c'].map(id => ({ id, location: id, question: id, route: 'current', critical: id === 'a' })),
    answers: [{ id: 'b', answer: '保存订单', source: 'user_relay', evidence: '对话' },
      { id: 'c', answer: '可能延迟', source: 'inference', evidence: '推测' }],
  }} />)
  fireEvent.click(screen.getByText(/等待用户回答.*1 项待答/))
  expect(screen.getByText(/用户转述 · 保存订单/)).toBeVisible()
  expect(screen.getByText(/模型推断 · 可能延迟/)).toBeVisible()
  expect(screen.getByText('待回答')).toBeVisible()
})
