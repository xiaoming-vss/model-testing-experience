import { isRunInProgress, runStatusMeta } from '@/domain/runs/status'
import type { ApiCaseGenerateTaskRunStatus } from '../types'

export function isApiCaseGenerateTaskRunInProgress(status?: ApiCaseGenerateTaskRunStatus) {
  return isRunInProgress(status)
}

export function getApiCaseGenerateTaskRunStatusMeta(status?: ApiCaseGenerateTaskRunStatus) {
  return runStatusMeta(status)
}
