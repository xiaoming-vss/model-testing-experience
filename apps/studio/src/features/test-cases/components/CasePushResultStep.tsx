import { CheckOutlined, InfoCircleOutlined } from '@ant-design/icons'
import { Alert, Button, Table } from 'antd'
import { ListPagination } from '@/shared/components/ListPagination'
import { footerRange, pageSlice, clampPage } from '@/shared/utils/pagination'
import { cx } from '@/shared/utils/cx'
import type { CasePushPreviewItem } from '../types'
import type { CasePushTargetState } from '../hooks/useCasePushTarget'
import type { CasePushFlowState } from '../hooks/useCasePushWorkflow'
import { summarizeResult } from '../utils/casePushModel'
import { useCompactTable } from '../hooks/useCompactTable'
import { CasePushReview } from './CasePushReview'
import { resultColumns } from './casePushColumns'
import {
  pushMetaTextClass,
  pushRailClass,
  pushRailFieldsClass,
  pushRailLabelClass,
  pushRailNoteClass,
  pushRailNoteIconClass,
  pushRailSectionClass,
  pushRailStatRowClass,
  pushRailStatValueClass,
  pushRailStrongClass,
  pushRailTermClass,
  pushRailValueClass,
  pushTablePaneClass,
  pushWorkspaceClass,
} from './casePushClasses'
import pushStyles from '../styles/case-push.module.css'

function ResultRail({ target, count, summary, onModify }: {
  target: CasePushTargetState
  count: number
  summary: ReturnType<typeof summarizeResult>
  onModify: () => void
}) {
  return <aside className={pushRailClass}>
    <section>
      <span className="tone-green grid h-11 w-11 place-items-center rounded-full border border-[var(--srf-tone-border)] bg-[var(--srf-tone-bg)] text-[var(--srf-tone-text)]"><CheckOutlined /></span>
      <p className="mt-2 text-[26px] font-semibold leading-[32px] tracking-[-0.02em] text-[var(--srf-text)]">{count} 条已写入</p>
      <p className="mt-1 text-[12px] leading-[18px] text-[var(--srf-text-muted)]">可按结果表中的禅道用例编号核对已写入的用例。</p>
    </section>
    <section className={pushRailSectionClass}>
      <p className={pushRailLabelClass}>写入位置</p>
      <dl className={pushRailFieldsClass}>
        <div className="grid grid-cols-[44px_minmax(0,1fr)] gap-2.5 border-b border-dashed border-[var(--srf-divider)] py-2">
          <dt className={pushRailTermClass}>执行</dt>
          <dd className={pushRailValueClass}>{target.executionText}</dd>
        </div>
        <div className="grid grid-cols-[44px_minmax(0,1fr)] gap-2.5 py-2">
          <dt className={pushRailTermClass}>需求</dt>
          <dd className={pushRailValueClass}>{target.storyText}</dd>
        </div>
      </dl>
      <button type="button" className="mt-1 inline-flex min-h-7 items-center border-0 bg-transparent p-0 text-[12px] font-medium text-[var(--srf-accent)]" onClick={onModify}>修改目标</button>
    </section>
    <section className={pushRailSectionClass}>
      <p className={pushRailLabelClass}>结果统计</p>
      <ul className="mt-2.5 grid gap-1.5 text-[12px] leading-[18px] text-[var(--srf-text-muted)]">
        <li className={pushRailStatRowClass}><i className="tone-blue h-1.5 w-1.5 rounded-full bg-[var(--srf-tone-text)]" />新建<b className={pushRailStatValueClass}>{summary.successNew}</b></li>
        <li className={pushRailStatRowClass}><i className="tone-green h-1.5 w-1.5 rounded-full bg-[var(--srf-tone-text)]" />更新 / 绑定<b className={pushRailStatValueClass}>{summary.successUpdate}</b></li>
        {summary.pendingCount > 0 && <li className={pushRailStatRowClass}><i className="tone-amber h-1.5 w-1.5 rounded-full bg-[var(--srf-tone-text)]" />待核对<b className={pushRailStatValueClass}>{summary.pendingCount}</b></li>}
        {summary.incompleteCount > 0 && <li className={pushRailStatRowClass}><i className="tone-red h-1.5 w-1.5 rounded-full bg-[var(--srf-tone-text)]" />未完成<b className={pushRailStatValueClass}>{summary.incompleteCount}</b></li>}
      </ul>
    </section>
    <div className={pushRailNoteClass}>
      <InfoCircleOutlined className={pushRailNoteIconClass} />
      <p className="m-0">可在禅道执行 <strong className={pushRailStrongClass}>{target.executionText}</strong> 中查看本次写入的用例。</p>
    </div>
  </aside>
}

export function CasePushResultStep({ target, flow }: { target: CasePushTargetState; flow: CasePushFlowState }) {
  const items = flow.items ?? []
  const compactTable = useCompactTable()
  const summary = summarizeResult(items, flow.choices, flow.importedCount)
  const current = clampPage(flow.page, items.length, flow.pageSize)
  const pageItems = pageSlice(items, current, flow.pageSize)
  const retry = flow.attempted && (flow.blocked || summary.incompleteCount > 0)
  const columns = resultColumns({ busy: flow.busy, onReview: flow.actions.openReview })
  return <div className={pushWorkspaceClass}>
    <ResultRail target={target} count={flow.importedCount} summary={summary} onModify={flow.actions.modifyTarget} />
    <section className="flex min-h-0 min-w-0 flex-col bg-[var(--srf-card)]">
      <div className="tone-green m-4 mb-0 flex flex-wrap items-center gap-3 rounded-[12px] border border-[var(--srf-tone-border)] bg-[var(--srf-tone-bg)] px-4 py-3.5">
        <span className="grid h-9 w-9 flex-none place-items-center rounded-full bg-[var(--srf-card)] text-[var(--srf-tone-text)]"><CheckOutlined /></span>
        <div className="min-w-0">
          <h3 className="m-0 text-[15px] font-semibold leading-[22px] text-[var(--srf-text)]">{summary.resultTitle}</h3>
          <p className="mt-0.5 mb-0 text-[12px] leading-[18px] text-[var(--srf-text-secondary)]">{target.executionText} · {target.storyText} · {summary.unsettledText}</p>
        </div>
        <div className="ml-auto flex flex-wrap items-center gap-4 max-narrow:ml-0 max-narrow:w-full">
          <span className="flex flex-col text-right max-narrow:text-left"><b className="text-[18px] font-semibold leading-[22px] tabular-nums text-[var(--srf-text)]">{summary.successNew}</b><span className={pushMetaTextClass}>新建</span></span>
          <span className="flex flex-col text-right max-narrow:text-left"><b className="text-[18px] font-semibold leading-[22px] tabular-nums text-[var(--srf-text)]">{summary.successUpdate}</b><span className={pushMetaTextClass}>更新 / 绑定</span></span>
          {summary.pendingCount > 0 && <span className="tone-amber flex flex-col text-right max-narrow:text-left"><b className="text-[18px] font-semibold leading-[22px] tabular-nums text-[var(--srf-tone-text)]">{summary.pendingCount}</b><span className={pushMetaTextClass}>待核对</span></span>}
          {summary.incompleteCount > 0 && <span className="tone-red flex flex-col text-right max-narrow:text-left"><b className="text-[18px] font-semibold leading-[22px] tabular-nums text-[var(--srf-tone-text)]">{summary.incompleteCount}</b><span className={pushMetaTextClass}>未完成</span></span>}
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-2 border-b border-[var(--srf-card-border)] px-5 py-2.5">
        <Button type="text" size="small" disabled={flow.busy} onClick={flow.actions.refreshPreview}>重新预览</Button>
        <Button type="text" size="small" disabled={flow.busy} onClick={flow.actions.modifyTarget}>修改目标</Button>
        {retry && <Button size="small" className="ml-auto" disabled={flow.busy || flow.blocked} onClick={flow.actions.submit}>用原请求查询／重试</Button>}
      </div>
      {flow.feedback && (flow.blocked || summary.incompleteCount > 0) && <div className="border-b border-[var(--srf-card-border)] px-5 py-3"><Alert showIcon type="warning" title="推送未全部完成" description={flow.feedback} /></div>}
      {flow.review
        ? <div className="min-h-0 flex-1 overflow-y-auto px-5 py-3">
            <CasePushReview key={flow.review.caseId} item={flow.review} owner={flow.owner} busy={flow.busy} onClose={flow.actions.closeReview} onConfirm={body => flow.actions.reconcileItem(flow.review!, body)} />
          </div>
        : <>
            <div className={cx(pushStyles.table, pushTablePaneClass)}>
              <Table<CasePushPreviewItem>
                className="case-push-table"
                tableLayout="fixed"
                rowKey="caseId"
                pagination={false}
                dataSource={pageItems}
                scroll={compactTable ? { x: 760 } : undefined}
                columns={columns}
                locale={{ emptyText: <div className="py-12 text-center text-[13px] text-[var(--srf-text-muted)]">暂无用例结果</div> }}
              />
            </div>
            <div className="flex flex-wrap items-center gap-3 border-t border-[var(--srf-card-border)] px-5 py-2.5">
              <span className="text-[12px] tabular-nums text-[var(--srf-text-muted)]">{footerRange(items.length, current, flow.pageSize)}</span>
              <div className="ml-auto">
                <ListPagination compact current={current} pageSize={flow.pageSize} total={items.length} loading={flow.busy} onChange={(page, size) => { flow.setPage(page); flow.setPageSize(size) }} />
              </div>
            </div>
          </>}
    </section>
  </div>
}
