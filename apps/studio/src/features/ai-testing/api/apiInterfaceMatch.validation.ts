import type { ExtractionAttempt } from './apiInterfaceMatch.api'

type RecordValue = Record<string, unknown>
type Check = (value: unknown) => boolean
export const record = (value: unknown): value is RecordValue =>
  typeof value === 'object' && value !== null && !Array.isArray(value)
export const id = (value: unknown): value is string => typeof value === 'string' && value.trim().length > 0
const text = (value: unknown) => typeof value === 'string'
export const integer = (value: unknown): value is number => typeof value === 'number' && Number.isSafeInteger(value) && value >= 0
const oneOf = (...values: string[]): Check => value => typeof value === 'string' && values.includes(value)
const nullable = (check: Check): Check => value => value === null || check(value)
export const fields = (checks: Record<string, Check>): Check => value =>
  record(value) && Object.entries(checks).every(([key, check]) => check(value[key]))

const extractionFields = fields({
  attemptId: id, status: oneOf('pending', 'claimed', 'running', 'success', 'failed', 'canceled', 'error'),
  candidateId: nullable(id), confirmationId: nullable(id), errorMessage: text,
})
export function isExtractionAttempt(value: unknown): value is ExtractionAttempt {
  return extractionFields(value)
}

export function checked<T>(value: unknown, accepts: (value: unknown) => boolean): T {
  if (!accepts(value)) throw new Error('接口匹配服务返回了无效响应，请重试。')
  return value as T
}
