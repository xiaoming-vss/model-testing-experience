import { Tag } from 'antd'
import { useEffect, useRef, useState } from 'react'
import type { UiRecordedCaseItem, UiRecordedStepMapping } from '../api/uiRecorded.contract'
import { isStepResultOk, replayEvidence, REPLAY_RESULTS } from '../utils/uiRecorded'
import {
  StepMappingRow,
  type UiRecordedStep,
  type UiRecordedStepResult,
} from './UiRecordedStepMappingRow'

function isAssertionKeyword(keyword?: string) {
  return Boolean(keyword && keyword.toLowerCase().startsWith('assert'))
}

function splitLeadingSetup(orders: number[], stepByOrder: Map<number, UiRecordedStep>) {
  const firstAssertIndex = orders.findIndex(order => isAssertionKeyword(stepByOrder.get(order)?.keyword))
  if (firstAssertIndex >= 3) {
    return {
      setupOrders: orders.slice(0, firstAssertIndex),
      coreOrders: orders.slice(firstAssertIndex),
    }
  }
  return { setupOrders: [] as number[], coreOrders: orders }
}

function MappingSectionCard({
  mapping,
  stepByOrder,
  replayByOrder,
  replayFailedStepOrder,
  replayErrorMessage,
  hoveredOrder,
  focusedOrder,
  isExpanded,
  onHoverOrder,
  onToggleExpand,
  onOpenReplay,
}: {
  mapping: UiRecordedStepMapping
  stepByOrder: Map<number, UiRecordedStep>
  replayByOrder: Map<number, UiRecordedStepResult>
  replayFailedStepOrder: number | null
  replayErrorMessage: string
  hoveredOrder: number | null
  focusedOrder: number | null
  isExpanded: boolean
  onHoverOrder: (order: number | null) => void
  onToggleExpand: () => void
  onOpenReplay?: () => void
}) {
  const { setupOrders, coreOrders } = splitLeadingSetup(mapping.mappedStepOrders, stepByOrder)
  const setupHasFailure = setupOrders.some(
    order => order === replayFailedStepOrder || !isStepResultOk(replayByOrder.get(order)),
  )
  const isSetupExpanded = Boolean(isExpanded || setupHasFailure)
  const coveredCount = mapping.expectationCoverage.filter(e => e.status === 'covered').length
  const setupDurationMs = setupOrders.reduce(
    (sum, order) => sum + (replayByOrder.get(order)?.durationMs ?? 0),
    0,
  )

  return (
    <section className="w-full overflow-hidden rounded-[10px] border border-[var(--app-surface-border)] bg-[var(--app-surface)]">
      <div className="space-y-1 border-b border-[var(--app-surface-divider)] bg-[var(--app-list-toolbar-bg)] px-4 py-3">
        <div className="text-xs font-semibold leading-snug text-[var(--app-surface-text)]">
          <span className="mr-1.5 font-mono text-[var(--app-accent)]">{mapping.sourceStepNo}.</span>
          {mapping.sourceAction}
        </div>
        <div className="pl-4 text-[11.5px] leading-relaxed text-[var(--app-surface-text-muted)]">
          预期 · {mapping.sourceExpected}
        </div>
      </div>

      <div className="grid grid-cols-1 divide-y divide-[var(--app-surface-divider)] xl:grid-cols-[minmax(280px,0.78fr)_minmax(0,1.42fr)] xl:divide-x xl:divide-y-0">
        <div className="flex min-w-0 flex-col gap-1 p-3">
          <div className="flex items-center justify-between px-2 pb-1 text-[11px] text-[var(--app-surface-text-muted)]">
            <span>预期覆盖核对</span>
            {mapping.expectationCoverage.length > 0 ? (
              <span className="font-mono tabular-nums">
                {coveredCount} / {mapping.expectationCoverage.length} 已覆盖
              </span>
            ) : null}
          </div>
          {mapping.expectationCoverage.length === 0 ? (
            <span className="px-2 py-1 text-xs text-[var(--app-surface-text-muted)]">暂无覆盖明细</span>
          ) : (
            mapping.expectationCoverage.map((entry, idx) => {
              const stepFailed =
                entry.stepOrder != null &&
                (entry.stepOrder === replayFailedStepOrder ||
                  !isStepResultOk(replayByOrder.get(entry.stepOrder)))
              return (
                <div
                  key={idx}
                  onMouseEnter={() => onHoverOrder(entry.stepOrder ?? null)}
                  onMouseLeave={() => onHoverOrder(null)}
                  className="flex items-start gap-2 rounded-[6px] px-2 py-1 text-[11.5px] leading-relaxed text-[var(--app-surface-text-muted)] transition-colors hover:bg-[var(--app-surface-hover)]"
                >
                  <Tag
                    color={stepFailed ? 'error' : entry.status === 'covered' ? 'success' : 'warning'}
                    className="m-0 shrink-0 text-[10.5px]"
                  >
                    {stepFailed ? '回放失败' : entry.status === 'covered' ? '已覆盖' : '未覆盖'}
                    {entry.stepOrder ? ` #${entry.stepOrder}` : ''}
                  </Tag>
                  <span className="min-w-0">
                    <span className="text-[var(--app-surface-text)]">{entry.quote}</span>
                    {entry.reason ? ` · ${entry.reason}` : ''}
                  </span>
                </div>
              )
            })
          )}
        </div>

        <div className="min-w-0">
          <div className="flex items-center justify-between border-b border-[var(--app-surface-divider)] bg-[var(--app-list-toolbar-bg)]/50 px-3 py-2 text-[11px] text-[var(--app-surface-text-muted)]">
            <span>录制步骤与定位器 ({mapping.mappedStepOrders.length} 步)</span>
            {setupOrders.length > 0 && isSetupExpanded && !setupHasFailure ? (
              <button
                type="button"
                onClick={onToggleExpand}
                className="cursor-pointer border-0 bg-transparent p-0 text-[11px] text-[var(--app-accent)] hover:underline"
              >
                收起前置步骤 ▴
              </button>
            ) : null}
          </div>

          {!mapping.mappedStepOrders.length ? (
            <span className="block px-3 py-3 text-xs text-[var(--app-surface-text-muted)]">未映射</span>
          ) : (
            <div className="divide-y divide-[var(--app-list-row-border)]">
              {setupOrders.length > 0 && !isSetupExpanded ? (
                <button
                  type="button"
                  onClick={onToggleExpand}
                  className="flex w-full cursor-pointer items-center justify-between border-0 bg-[var(--app-list-toolbar-bg)]/40 px-3 py-2 text-left text-[11.5px] text-[var(--app-surface-text-muted)] transition-colors hover:bg-[var(--app-surface-hover)]"
                >
                  <span className="truncate">
                    #{setupOrders[0]} ~ #{setupOrders[setupOrders.length - 1]} · 前置操作步骤（
                    {setupOrders.length} 步{setupDurationMs > 0 ? `，共 ${setupDurationMs} ms` : ''}）
                  </span>
                  <span className="ml-2 shrink-0 text-[var(--app-accent)]">展开 ▾</span>
                </button>
              ) : null}
              {setupOrders.length > 0 && isSetupExpanded
                ? setupOrders.map(order => (
                    <StepMappingRow
                      key={order}
                      order={order}
                      step={stepByOrder.get(order)}
                      result={replayByOrder.get(order)}
                      fallbackError={order === replayFailedStepOrder ? replayErrorMessage : undefined}
                      highlighted={hoveredOrder === order || focusedOrder === order}
                      muted
                      onOpenReplay={onOpenReplay}
                    />
                  ))
                : null}
              {coreOrders.map(order => (
                <StepMappingRow
                  key={order}
                  order={order}
                  step={stepByOrder.get(order)}
                  result={replayByOrder.get(order)}
                  fallbackError={order === replayFailedStepOrder ? replayErrorMessage : undefined}
                  highlighted={hoveredOrder === order || focusedOrder === order}
                  onOpenReplay={onOpenReplay}
                />
              ))}
            </div>
          )}
        </div>
      </div>
    </section>
  )
}

export function CaseMappingPanel({
  item,
  focusStepSignal,
  onOpenReplay,
}: {
  item: UiRecordedCaseItem
  focusStepSignal?: { order: number; nonce: number } | null
  onOpenReplay?: () => void
}) {
  const containerRef = useRef<HTMLDivElement>(null)
  const [hoveredOrder, setHoveredOrder] = useState<number | null>(null)
  const [focusedOrder, setFocusedOrder] = useState<number | null>(null)
  const [expandedSetup, setExpandedSetup] = useState<Record<number, boolean>>({})

  useEffect(() => {
    if (!focusStepSignal) return
    const targetOrder = focusStepSignal.order
    setFocusedOrder(targetOrder)

    const stepMap = new Map(
      item.stepsJson
        .filter((step): step is UiRecordedStep & { orderNo: number } => step.orderNo != null)
        .map(step => [step.orderNo, step]),
    )
    const toExpand: Record<number, boolean> = {}
    for (const mapping of item.stepMapping) {
      const { setupOrders } = splitLeadingSetup(mapping.mappedStepOrders, stepMap)
      if (setupOrders.includes(targetOrder)) {
        toExpand[mapping.sourceStepNo] = true
      }
    }
    if (Object.keys(toExpand).length > 0) {
      setExpandedSetup(prev => ({ ...prev, ...toExpand }))
    }

    const frame = window.requestAnimationFrame(() => {
      const row = containerRef.current?.querySelector<HTMLElement>(`[data-step-order="${targetOrder}"]`)
      row?.scrollIntoView?.({ behavior: 'smooth', block: 'center' })
    })
    const timer = window.setTimeout(() => setFocusedOrder(null), 1600)
    return () => {
      window.cancelAnimationFrame(frame)
      window.clearTimeout(timer)
    }
  }, [focusStepSignal, item.stepMapping, item.stepsJson])

  if (!item.stepMapping.length) {
    return (
      <p className="m-0 py-6 text-center text-xs text-[var(--app-surface-text-muted)]">
        暂无步骤映射
      </p>
    )
  }

  const stepByOrder = new Map(
    item.stepsJson
      .filter((step): step is UiRecordedStep & { orderNo: number } => step.orderNo != null)
      .map(step => [step.orderNo, step]),
  )
  const replay = replayEvidence(item)
  const replayByOrder = new Map(
    (replay?.stepResults ?? [])
      .filter((r): r is UiRecordedStepResult & { orderNo: number } => r.orderNo != null)
      .map(r => [r.orderNo, r]),
  )

  return (
    <div ref={containerRef} className="flex w-full flex-col gap-3.5">
      {item.stepMapping.map(mapping => (
        <MappingSectionCard
          key={mapping.sourceStepNo}
          mapping={mapping}
          stepByOrder={stepByOrder}
          replayByOrder={replayByOrder}
          replayFailedStepOrder={replay?.failedStepOrder ?? null}
          replayErrorMessage={replay?.errorMessage ?? ''}
          hoveredOrder={hoveredOrder}
          focusedOrder={focusedOrder}
          isExpanded={Boolean(expandedSetup[mapping.sourceStepNo])}
          onHoverOrder={setHoveredOrder}
          onToggleExpand={() =>
            setExpandedSetup(prev => ({
              ...prev,
              [mapping.sourceStepNo]: !prev[mapping.sourceStepNo],
            }))
          }
          onOpenReplay={onOpenReplay}
        />
      ))}
    </div>
  )
}

export function CaseReplayPanel({ item }: { item: UiRecordedCaseItem }) {
  const replay = replayEvidence(item)
  if (!replay) {
    return (
      <p className="m-0 py-6 text-center text-xs text-[var(--app-surface-text-muted)]">
        未进入独立回放验证阶段
      </p>
    )
  }
  if (!replay.stepResults.length) {
    return (
      <p className="m-0 py-6 text-center text-xs text-[var(--app-surface-text-muted)]">
        暂无回放步骤明细
      </p>
    )
  }

  return (
    <div className="overflow-hidden rounded-[8px] border border-[var(--app-surface-divider)]">
      {replay.stepResults.map((step, idx) => {
        const isOk = step.status ? step.status === 'success' : Boolean(step.success)
        const statusLabel = step.status ? (REPLAY_RESULTS[step.status] ?? step.status) : isOk ? '成功' : '失败'
        return (
          <div
            key={`${step.orderNo ?? idx}:${idx}`}
            className={`grid grid-cols-[32px_10px_minmax(0,1fr)_auto] items-center gap-2 border-b border-[var(--app-list-row-border)] px-3 py-2 text-xs last:border-b-0 ${
              isOk ? '' : 'bg-[color-mix(in_srgb,var(--ant-color-error)_10%,transparent)]'
            }`}
          >
            <span className="font-mono text-[11px] text-[var(--app-surface-text-muted)]">
              #{step.orderNo ?? idx + 1}
            </span>
            <span
              className={`h-1.5 w-1.5 rounded-full ${
                isOk ? 'bg-[var(--ant-color-success)]' : 'bg-[var(--ant-color-error)]'
              }`}
            />
            <div className="min-w-0">
              <div className="truncate font-medium text-[var(--app-surface-text)]">
                {step.stepName || step.keyword || `步骤 ${step.orderNo ?? idx + 1}`}
              </div>
              {step.errorMessage ? (
                <div className="break-words font-mono text-[11px] text-[var(--ant-color-error)]">
                  {step.errorMessage}
                </div>
              ) : null}
            </div>
            <div className="flex shrink-0 items-center gap-2 text-[11px] tabular-nums text-[var(--app-surface-text-muted)]">
              <Tag color={isOk ? 'success' : 'error'} className="m-0 text-[10.5px]">
                {statusLabel}
              </Tag>
              {step.screenshotPath ? <Tag className="m-0 text-[10.5px]">截图</Tag> : null}
              {step.durationMs != null ? <span className="font-mono">{step.durationMs} ms</span> : null}
            </div>
          </div>
        )
      })}
    </div>
  )
}

export function CaseScriptPanel({ item }: { item: UiRecordedCaseItem }) {
  if (!item.stepsJson.length) {
    return (
      <p className="m-0 py-6 text-center text-xs text-[var(--app-surface-text-muted)]">
        暂无已录制的 UI 步骤
      </p>
    )
  }

  return (
    <div className="overflow-x-auto rounded-[8px] border border-[var(--app-surface-divider)]">
      <table className="w-full border-collapse text-left text-xs">
        <thead>
          <tr className="border-b border-[var(--app-surface-border)] bg-[var(--app-list-toolbar-bg)] text-[11px] font-semibold text-[var(--app-surface-text-muted)]">
            <th className="w-11 px-3 py-2">#</th>
            <th className="w-28 px-3 py-2">动作</th>
            <th className="px-3 py-2">步骤名称</th>
            <th className="px-3 py-2">定位器</th>
            <th className="px-3 py-2">输入 / 预期值</th>
          </tr>
        </thead>
        <tbody>
          {item.stepsJson.map(step => (
            <tr
              key={step.orderNo}
              className="border-b border-[var(--app-list-row-border)] last:border-b-0"
            >
              <td className="px-3 py-2 font-mono text-[11px] text-[var(--app-surface-text-muted)]">
                {step.orderNo}
              </td>
              <td className="px-3 py-2">
                <span className="inline-flex rounded-[5px] border border-[var(--app-surface-border)] bg-[var(--app-surface-chip)] px-1.5 py-0.5 font-mono text-[11px] text-[var(--app-surface-text)]">
                  {step.keyword}
                </span>
              </td>
              <td className="px-3 py-2 font-medium text-[var(--app-surface-text)]">
                {step.stepName || '—'}
              </td>
              <td className="px-3 py-2 font-mono text-[11px] text-[var(--app-accent)]">
                {step.locatorValue ? `${step.locatorType || 'locator'}: ${step.locatorValue}` : '—'}
              </td>
              <td className="px-3 py-2 font-mono text-[11px] text-[var(--app-surface-text-muted)]">
                {step.operationValue || step.expectValue || '—'}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
