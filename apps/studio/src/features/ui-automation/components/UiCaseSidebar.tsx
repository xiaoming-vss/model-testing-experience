import { Link } from 'react-router-dom'
import { libraryCardShellClass, libraryMetaTextClass } from '@/shared/utils/libraryClasses'
import type { useUiCaseOptions } from '../hooks/useUiCaseOptions'
import type { UiTestCase } from '../types'
import { countUiStepCategories } from '../utils/stepCategory'
import type { UiTestStepFormValue } from '../utils/uiTestCaseEditor'
import { UiCaseBindings } from './UiCaseBindings'
import { UiCaseMetadata } from './UiCaseMetadata'

type Props = {
  item: UiTestCase
  steps: UiTestStepFormValue[]
  options: ReturnType<typeof useUiCaseOptions>
  canWrite: boolean
  disabled: boolean
}

export function UiCaseSidebar({ item, steps, options, canWrite, disabled }: Props) {
  const counts = countUiStepCategories(steps)
  const total = counts.total || 1
  const needsReview = item.functionLinks.some((link) => link.needsReview)

  return (
    <aside className={`${libraryCardShellClass} min-w-0`}>
      <div className="flex flex-none items-center justify-between border-b border-[var(--srf-card-border)] px-4 py-3">
        <strong className="text-[13.5px] text-[var(--srf-text)]">用例属性与覆盖</strong>
        {needsReview && <span className="tp-tone-tag tone-amber">待复核</span>}
      </div>
      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto">
        <section className="flex flex-col gap-2.5 border-b border-[var(--srf-divider)] p-4">
          <div className="flex items-center justify-between text-xs">
            <strong className="text-[var(--srf-text)]">步骤构成</strong>
            <span className="font-mono text-[var(--srf-text-muted)]">共 {counts.total} 步</span>
          </div>
          <div className="flex h-1.5 gap-0.5 overflow-hidden rounded-full bg-[var(--srf-track)]">
            {counts.nav > 0 && (
              <span
                className="bg-[var(--app-status-review-text)]"
                style={{ width: `${(counts.nav / total) * 100}%` }}
              />
            )}
            {counts.action > 0 && (
              <span
                className="bg-[var(--app-accent)]"
                style={{ width: `${(counts.action / total) * 100}%` }}
              />
            )}
            {counts.assert > 0 && (
              <span
                className="bg-[var(--app-status-approved-text)]"
                style={{ width: `${(counts.assert / total) * 100}%` }}
              />
            )}
          </div>
          <div className="flex justify-between text-xs text-[var(--srf-text-muted)]">
            <span>导航 <strong className="text-[var(--srf-text)]">{counts.nav}</strong></span>
            <span>交互操作 <strong className="text-[var(--srf-text)]">{counts.action}</strong></span>
            <span>结果断言 <strong className="text-[var(--srf-text)]">{counts.assert}</strong></span>
          </div>
        </section>

        <section className="flex flex-col gap-2 border-b border-[var(--srf-divider)] p-4">
          <strong className="text-xs text-[var(--srf-text)]">基础信息</strong>
          <fieldset disabled={disabled} className="m-0 grid min-w-0 gap-1 border-0 p-0">
            <UiCaseMetadata options={options} disabled={disabled} />
          </fieldset>
        </section>

        <section className="flex flex-col gap-4 p-4">
          <UiCaseBindings item={item} canWrite={canWrite} />
          <div className="grid min-w-0 gap-2 border-t border-[var(--srf-divider)] pt-4">
            <strong className="text-xs text-[var(--srf-text)]">引用测试集（{item.suiteRefs.length}）</strong>
            {item.suiteRefs.length === 0 ? (
              <span className={libraryMetaTextClass}>暂未被任何 UI 测试集引用</span>
            ) : (
              item.suiteRefs.map((ref) => (
                <Link
                  key={ref.itemId}
                  to={`/ui-automation/suites/${ref.suiteId}`}
                  className="flex items-center justify-between rounded-md border border-[var(--srf-card-border)] bg-[var(--srf-card-meta-bg)] px-3 py-2 text-xs text-[var(--srf-accent)] hover:border-[var(--srf-accent)]"
                >
                  <span className="truncate">{ref.suiteName} · #{ref.orderNo} {ref.enabled ? '' : '（已停用）'}</span>
                  <span className="ml-2 flex-none text-[var(--srf-text-muted)]">↗</span>
                </Link>
              ))
            )}
          </div>
        </section>
      </div>
    </aside>
  )
}
