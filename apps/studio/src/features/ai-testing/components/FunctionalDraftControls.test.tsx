import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { useState } from 'react'
import { afterEach, expect, it } from 'vitest'
import { readCases, rebindStep, updateCaseDraft } from '../utils/functionalDraft'
import { StepEditor } from './FunctionalDraftControls'

afterEach(cleanup)
const original = JSON.stringify({
  cases: [{ case_id: 'C1', test_steps: ['提交', '查看'], expected_results: ['保存成功', '显示记录'], sourcePoints: [{ stage: 'case_names', pointId: 'P1' }] }],
  acceptanceEvidence: [{ id: 'G1', status: 'mapped', expected: '保存成功', pointIds: ['P1'], evidence: [{ caseId: 'C1', assertionId: 'G1.1', assertion: '保存成功', step: 1, action: '提交', expected: '保存成功' }] }],
})
function Editor() {
  const [value, setValue] = useState(original)
  return <><output>{value}</output><StepEditor row={readCases(value).doc.cases[0]} onChange={patch => setValue(updateCaseDraft(value, 0, patch))} /></>
}

it('存量步骤先绑定身份，前插、移动和删除不按旧序号错绑', () => {
  render(<Editor />)
  const read = () => JSON.parse(screen.getByRole('status').textContent!)
  fireEvent.click(screen.getAllByText('前插')[0])
  expect(read().acceptanceEvidence[0].evidence[0]).toMatchObject({ step: 2, stepId: 'S1', action: '提交' })
  fireEvent.change(screen.getByLabelText('步骤 1 · 操作'), { target: { value: '打开页面' } })
  fireEvent.click(screen.getAllByText('下移')[1])
  expect(read().cases[0].stepIds[2]).toBe('S1')
  fireEvent.click(screen.getAllByText('上移')[2])
  fireEvent.click(screen.getByText('添加步骤'))
  expect(new Set(read().cases[0].stepIds).size).toBe(4)
  fireEvent.click(screen.getAllByText('删除步骤')[1])
  expect(read().acceptanceEvidence[0]).toMatchObject({ status: 'needs_review', evidence: [] })
  const updated = JSON.parse(rebindStep(JSON.stringify(read()), 'G1', 0, 0, 1))
  expect(updated.acceptanceEvidence[0].evidence[0]).toMatchObject({ stepId: 'S2', action: '查看', step: 2 })
})
