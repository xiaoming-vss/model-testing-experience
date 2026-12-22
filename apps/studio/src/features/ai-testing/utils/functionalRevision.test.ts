import { describe, expect, it } from 'vitest'
import { createQuestionRevisionDraft, parseQuestionRevisionDraft, updateQuestionRevisionDraft, revisionInstructionText, getRevisionQuestions } from './functionalRevision'

const questions = [{ id: 'Q01', question: '离线时如何提示？' }, { id: 'Q02', question: '解绑入口在哪里？' }]
describe('优化问题草稿', () => {
  it.each([
    { openQuestions: questions },
    JSON.stringify({ openQuestions: questions }),
    { requirementAnalysis: { openQuestions: questions } },
    JSON.stringify({ requirementAnalysis: JSON.stringify({ openQuestions: questions }) }),
  ])('兼容直接分析和嵌套配置', (input) => {
    expect(getRevisionQuestions(input)).toEqual([{ id: 'Q01', question: '离线时如何提示？' }, { id: 'Q02', question: '解绑入口在哪里？' }])
  })
  it('忽略无效问题，为缺失编号提供编号', () => {
    expect(getRevisionQuestions({ openQuestions: [null, { question: ' ' }, { question: ' 哪个入口？ ' }] })).toEqual([{ id: 'Q03', question: '哪个入口？' }])
    expect(getRevisionQuestions('invalid')).toEqual([])
  })
  it('两阶段需求产物保留问题编号并排除历史已解决项', () => {
    expect(getRevisionQuestions(JSON.stringify({ questions: [
      { id: 'Q07', question: ' 结果如何展示？ ', status: 'open' },
      { id: 'Q08', question: '已确认的入口？', status: 'resolved' },
    ] }))).toEqual([{ id: 'Q07', question: '结果如何展示？' }])
    expect(getRevisionQuestions({ questions: [], openQuestions: questions })).toEqual([])
  })
  it('未填写答复时可单独提交补充要求', () => {
    const draft = parseQuestionRevisionDraft(createQuestionRevisionDraft(questions))!
    expect(draft.answers).toEqual(['', ''])
    expect(revisionInstructionText(updateQuestionRevisionDraft({ ...draft, instruction: ' 仅调整格式 ' }))).toBe('仅调整格式')
  })
})

it('逐题答复只提交已填写内容，并保留其他问题待确认', () => {
  expect(revisionInstructionText(' 保留原文 ')).toBe('保留原文')
  const initial = createQuestionRevisionDraft([{ id: 'Q1', question: '第一题？' }, { id: 'Q2', question: '第二题？' }])
  expect(revisionInstructionText(initial)).toBe('')
  const draft = parseQuestionRevisionDraft(initial)!
  const text = revisionInstructionText(updateQuestionRevisionDraft({ ...draft, answers: ['第一行\n第二行', ''], instruction: '保留原文' }))
  expect(text).toContain('【Q1】第一题？\n答复：第一行\n第二行')
  expect(text).not.toContain('【Q2】')
  expect(text).not.toContain('未填写的问题继续保留为待确认')
  expect(text).toContain('其他优化要求：保留原文')
})
