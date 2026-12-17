import { RightOutlined } from '@ant-design/icons'
import { Spin } from 'antd'
import dayjs from 'dayjs'
import { Link } from 'react-router-dom'
import type { Requirement, TestOrder } from '@/services/api'
import { StackedCaseBar } from './SprintKpiStrip'
import { percentValue } from '../utils/sprintMetrics'
import {
  sprintCardHeaderClass,
  sprintCardTitleClass,
  sprintCardTitleGroupClass,
  sprintCountBadgeClass,
  sprintMetaNumClass,
  sprintPanelCardClass,
  sprintTwoColGridClass,
} from '../utils/sprintSurfaceClasses'

const ORDER_STATUS_META: Record<string, { label: string; toneClass: string }> = {
  pending: {
    label: '未开始',
    toneClass: 'border-[var(--srf-card-border)] bg-[var(--srf-card-meta-bg)] text-[var(--srf-text-muted)]',
  },
  in_progress: {
    label: '执行中',
    toneClass: 'border-[var(--srf-accent-border)] bg-[var(--srf-accent-soft)] text-[var(--srf-accent)]',
  },
  completed: {
    label: '已完成',
    toneClass: 'border-[var(--app-status-completed-border)] bg-[var(--app-status-completed-bg)] text-[var(--app-status-completed-text)]',
  },
}

const drilldownLinkClass = 'inline-flex items-center gap-1 text-[12px] font-medium leading-[18px] text-[var(--app-list-name)] hover:text-[var(--app-list-name-hover)] hover:underline'
const drilldownNameClass = 'block truncate text-[13px] leading-[22px] text-[var(--app-list-name)] hover:text-[var(--app-list-name-hover)] hover:underline'
const drilldownNameRowClass = 'flex min-w-0 items-center gap-2'
const drilldownEmptyClass = 'px-4 py-6 text-center text-[12px] leading-[18px] text-[var(--srf-text-muted)]'

function formatShortTime(value?: string) {
  if (!value) return '—'
  const parsed = dayjs(value)
  return parsed.isValid() ? parsed.format('MM-DD HH:mm') : value
}

function formatRequirementSource(req: Requirement) {
  if (req.documentFilename) return req.documentFilename
  if (req.documentType === 'richtext') return '富文本需求'
  if (req.documentType === 'word' || req.documentType === 'docx') return 'Word 需求文档'
  return '需求文档'
}

function SprintRequirementsCard({
  sprintId,
  requirements,
  requirementsTotal,
  requirementsLoading,
  onOpenRequirements,
}: {
  sprintId: string
  requirements: Requirement[]
  requirementsTotal: number
  requirementsLoading: boolean
  onOpenRequirements?: () => void
}) {
  return (
    <section className={`${sprintPanelCardClass} flex min-w-0 flex-col`}>
      <div className={sprintCardHeaderClass}>
        <div className={sprintCardTitleGroupClass}>
          <h2 className={sprintCardTitleClass}>本迭代需求</h2>
          <span className={sprintCountBadgeClass}>{requirementsTotal}</span>
        </div>
        {onOpenRequirements ? (
          <button
            type="button"
            className={`cursor-pointer border-0 bg-transparent p-0 font-[inherit] ${drilldownLinkClass}`}
            onClick={onOpenRequirements}
          >
            切到需求管理 <RightOutlined className="text-[10px]" />
          </button>
        ) : (
          <Link to={`/projects?sprint=${encodeURIComponent(sprintId)}`} className={drilldownLinkClass}>
            查看全部 <RightOutlined className="text-[10px]" />
          </Link>
        )}
      </div>

      {requirementsLoading ? (
        <div className="grid min-h-[120px] place-items-center p-4">
          <Spin size="small" />
        </div>
      ) : requirements.length === 0 ? (
        <div className={drilldownEmptyClass}>本迭代暂无关联需求</div>
      ) : (
        <div className="divide-y divide-[var(--app-list-row-border)]">
          {requirements.map((req) => {
            const rowKey = req.requirementId || req.name
            return (
              <div
                key={rowKey}
                className="flex items-center justify-between gap-3 px-4 py-3 transition-colors hover:bg-[var(--srf-hover)]"
              >
                <div className="min-w-0 flex-1">
                  {req.requirementId ? (
                    <Link to={`/requirements/${req.requirementId}`} className={drilldownNameClass} title={req.name}>
                      {req.name}
                    </Link>
                  ) : (
                    <div className="truncate text-[13px] leading-[22px] text-[var(--srf-text)]">{req.name}</div>
                  )}
                  <div className="truncate text-[12px] leading-[18px] text-[var(--srf-text-muted)]">
                    {formatRequirementSource(req)}
                  </div>
                </div>
                <span className={`${sprintMetaNumClass} shrink-0`}>
                  {formatShortTime(req.updatedAt ?? req.createdAt)}
                </span>
              </div>
            )
          })}
        </div>
      )}
    </section>
  )
}

export function SprintDrilldownSection({
  sprintId,
  testOrders,
  testOrdersTotal,
  testOrdersLoading,
  requirements,
  requirementsTotal,
  requirementsLoading,
  onOpenRequirements,
}: {
  sprintId: string
  testOrders: TestOrder[]
  testOrdersTotal: number
  testOrdersLoading: boolean
  requirements: Requirement[]
  requirementsTotal: number
  requirementsLoading: boolean
  onOpenRequirements?: () => void
}) {
  return (
    <div className={sprintTwoColGridClass}>
      <section className={`${sprintPanelCardClass} flex min-w-0 flex-col`}>
        <div className={sprintCardHeaderClass}>
          <div className={sprintCardTitleGroupClass}>
            <h2 className={sprintCardTitleClass}>本迭代测试单</h2>
            <span className={sprintCountBadgeClass}>{testOrdersTotal}</span>
          </div>
          <Link to="/testing?tab=orders" className={drilldownLinkClass}>
            查看全部 <RightOutlined className="text-[10px]" />
          </Link>
        </div>

        {testOrdersLoading ? (
          <div className="grid min-h-[120px] place-items-center p-4">
            <Spin size="small" />
          </div>
        ) : testOrders.length === 0 ? (
          <div className={drilldownEmptyClass}>本迭代暂未创建测试单，可前往测试单模块创建并关联用例</div>
        ) : (
          <div className="divide-y divide-[var(--app-list-row-border)]">
            {testOrders.map((order) => {
              const total = order.entriesTotal ?? 0
              const executed = order.entriesExecuted ?? 0
              const passed = order.entriesPassed ?? 0
              const failed = (order.entriesFailed ?? 0) + (order.entriesBlocked ?? 0)
              const unexecuted = Math.max(total - executed, 0)
              const execRate = percentValue(executed, total)
              const statusMeta = ORDER_STATUS_META[order.status ?? ''] ?? {
                label: order.status || '未开始',
                toneClass: ORDER_STATUS_META.pending.toneClass,
              }
              const rowKey = order.orderId || order.name

              return (
                <div
                  key={rowKey}
                  className="grid grid-cols-1 items-center gap-3 px-4 py-3 transition-colors hover:bg-[var(--srf-hover)] sm:grid-cols-[minmax(0,1fr)_minmax(200px,300px)_68px]"
                >
                  <div className="min-w-0">
                    <div className={drilldownNameRowClass}>
                      {order.orderId ? (
                        <Link to={`/test-orders/${order.orderId}`} className={drilldownNameClass} title={order.name}>
                          {order.name}
                        </Link>
                      ) : (
                        <div className="truncate text-[13px] leading-[22px] text-[var(--srf-text)]">{order.name}</div>
                      )}
                      {order.testedVersion ? (
                        <span
                          className="shrink-0 rounded-[6px] border border-[var(--srf-divider)] bg-[var(--srf-card-meta-bg)] px-1.5 py-0.5 text-[12px] leading-4 tabular-nums text-[var(--srf-text-secondary)]"
                          title={`被测版本：${order.testedVersion}`}
                        >
                          {order.testedVersion}
                        </span>
                      ) : null}
                    </div>
                    <div className={sprintMetaNumClass}>更新于 {formatShortTime(order.updatedAt ?? order.createdAt)}</div>
                  </div>

                  <div className="flex min-w-0 flex-col gap-1">
                    <StackedCaseBar
                      success={passed}
                      failed={failed}
                      unexecuted={unexecuted}
                      total={total}
                    />
                    <div className="flex items-center justify-between text-[12px] leading-4 tabular-nums text-[var(--srf-text-muted)]">
                      <span>已执行 {executed}/{total}</span>
                      <span>{execRate}%</span>
                    </div>
                  </div>

                  <div className="hidden justify-end sm:flex">
                    <span className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[12px] leading-[18px] ${statusMeta.toneClass}`}>
                      {statusMeta.label}
                    </span>
                  </div>
                </div>
              )
            })}
          </div>
        )}
      </section>

      <SprintRequirementsCard
        sprintId={sprintId}
        requirements={requirements}
        requirementsTotal={requirementsTotal}
        requirementsLoading={requirementsLoading}
        onOpenRequirements={onOpenRequirements}
      />
    </div>
  )
}
