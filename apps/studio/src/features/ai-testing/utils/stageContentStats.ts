import type { PerfReview } from '../api/generationCandidates.contract'
import { parseJsonRecord, toRecord, toRecordArray } from '@/shared/utils/value'
import { caseVerificationCounts } from './historicalCaseVerificationView'
import { historicalRelationCounts } from './historicalRelationView'

export type StageContentStat = [value: number, unit: string]

/** 阶段侧栏「内容概况」；只统计该阶段产物里真实存在的对象，没有可统计内容时返回 null。 */
export function stageContentStats(stage: string, content?: string | null, materialContent?: string | null, review?: PerfReview): StageContentStat[] | null {
  if (!content) return null
  if (stage === 'historical_requirement_relations') return historicalRelationCounts(content)
  if (stage === 'historical_test_case_verification') return caseVerificationCounts(content, materialContent)
  if (stage.startsWith('perf_')) {
    const value = parseJsonRecord(content)
    const final = stage === 'perf_cases'
    const rows = final ? value?.cases : stage === 'perf_plans' ? value?.plans : value?.scenarios
    if (!Array.isArray(rows)) return null
    const stats: StageContentStat[] = [[rows.length, final ? '条用例' : stage === 'perf_plans' ? '份方案' : '个场景']]
    const status = final ? '直接请求' : '场景关联'
    if (review?.interfaces.length) stats.push([review.interfaces.filter(x => x.status === status).length, '/ ' + review.interfaces.length + ' 接口'])
    const pending = review?.audit?.items.filter(x => x.state === 'human').length
    if (pending) stats.push([pending, '项待确认'])
    return stats
  }
  if (stage !== 'extracting_text') return null
  const record = parseJsonRecord(content)
  if (!record) return null
  let sections = 0
  let rules = 0
  toRecordArray(record.functions).forEach((entry) => {
    const entrySections = Array.isArray(entry.sections) ? entry.sections : []
    sections += entrySections.length
    entrySections.forEach((section) => {
      const items = toRecord(section)?.items
      if (Array.isArray(items)) rules += items.length
    })
  })
  const questions = Array.isArray(record.questions) ? record.questions.length : 0
  return sections || rules || questions
    ? [[sections, '个章节'], [rules, '条规则'], [questions, '个待确认']]
    : null
}
