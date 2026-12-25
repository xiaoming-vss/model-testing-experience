import type { UiTestStepFormValue } from './uiTestCaseEditor'

export type UiStepCategory = 'nav' | 'action' | 'assert'
export type UiStepCategoryFilter = 'all' | UiStepCategory

const NAV_KEYWORDS = new Set(['open', 'reload'])
const ASSERT_KEYWORDS = new Set(['assert_text', 'assert_visible', 'assert_hidden', 'assert_url', 'wait_text'])

export function getUiStepCategory(keyword?: string): UiStepCategory {
  if (keyword && NAV_KEYWORDS.has(keyword)) return 'nav'
  if (keyword && ASSERT_KEYWORDS.has(keyword)) return 'assert'
  return 'action'
}

export function getUiStepKeywordToneClass(keyword?: string): string {
  const category = getUiStepCategory(keyword)
  if (category === 'nav') return 'bg-[var(--app-status-review-bg)] text-[var(--app-status-review-text)]'
  if (category === 'assert') return 'bg-[var(--app-status-approved-bg)] text-[var(--app-status-approved-text)]'
  return 'bg-[var(--app-accent-surface)] text-[var(--app-accent)]'
}

export function matchesUiStepFilter(
  step: UiTestStepFormValue | undefined,
  category: UiStepCategoryFilter,
  query: string,
): boolean {
  if (category !== 'all' && getUiStepCategory(step?.keyword) !== category) return false
  const normalized = query.trim().toLowerCase()
  if (!normalized) return true
  return [step?.stepName, step?.keyword, step?.locatorType, step?.locatorValue, step?.operationValue]
    .some((part) => part?.toLowerCase().includes(normalized))
}

export function countUiStepCategories(steps: UiTestStepFormValue[]) {
  let nav = 0
  let action = 0
  let assert = 0
  for (const step of steps) {
    const category = getUiStepCategory(step?.keyword)
    if (category === 'nav') nav += 1
    else if (category === 'assert') assert += 1
    else action += 1
  }
  return { nav, action, assert, total: steps.length }
}
