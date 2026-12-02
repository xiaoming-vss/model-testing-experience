import { CheckOutlined, InfoCircleOutlined, RightOutlined } from '@ant-design/icons'
import { Alert, Button, Checkbox, Form, InputNumber, Select, Table } from 'antd'
import { useEffect, useState, type ReactNode } from 'react'
import { cx } from '@/shared/utils/cx'
import type { CasePushPreviewItem, CasePushReconcilePayload } from '../types'
import type { CasePushTargetState } from '../hooks/useCasePushTarget'
import type { CasePushFlowState } from '../hooks/useCasePushWorkflow'
import { summarizeChoices, summarizeResult, type TargetValues } from '../utils/casePushModel'
import { CasePushReview } from './CasePushReview'
import { previewColumns, resultColumns } from './casePushColumns'
import { ChipRow, StatusChip, TargetChip } from './casePushUi'

export function CasePushTargetStep({ target, flow, count, suiteName }: {
  target: CasePushTargetState
  flow: CasePushFlowState
  count: number
  suiteName?: string
}) {
  const { form, zentao, executionOptions, storyOptions, values } = target
  return <div className="grid grid-cols-[250px_minmax(0,1fr)] gap-6 max-narrow-sm:grid-cols-1">
    <aside className="flex flex-col gap-1 self-start rounded-[var(--srf-radius-card)] border border-[var(--srf-card-border)] bg-[var(--srf-hover)] p-4">
      <span className="text-[12px] leading-[18px] text-[var(--srf-text-secondary)]">本次导入</span>
      <div className="flex items-baseline gap-1.5">
        <strong className="text-[34px] font-semibold leading-none tracking-[-0.02em] tabular-nums text-[var(--srf-text)]">{count}</strong>
        <span className="text-[12px] leading-[18px] text-[var(--srf-text-muted)]">条用例</span>
      </div>
      <dl className="mt-4 grid gap-2 border-t border-[var(--srf-divider)] pt-3 text-[12px]">
        <div className="flex items-start justify-between gap-3">
          <dt className="flex-none text-[var(--srf-text-secondary)]">来源</dt>
          <dd className="m-0 min-w-0 truncate text-right text-[var(--srf-text)]" title={suiteName ?? '当前测试集'}>{suiteName ?? '当前测试集'}</dd>
        </div>
        <div className="flex items-start justify-between gap-3">
          <dt className="flex-none text-[var(--srf-text-secondary)]">项目</dt>
          <dd className="m-0 min-w-0 truncate text-right text-[var(--srf-text)]" title={target.project?.name ?? '当前项目'}>{target.project?.name ?? '当前项目'}</dd>
        </div>
      </dl>
      <div className="mt-4 flex gap-2 rounded-[var(--srf-radius-control)] border border-[var(--srf-card-border)] bg-[var(--srf-card)] p-2.5 text-[12px] leading-[18px] text-[var(--srf-text-secondary)]">
        <InfoCircleOutlined className="mt-0.5 flex-none text-[var(--srf-accent)]" />
        <p className="m-0">同名用例不会自动覆盖。预览时可选择新建，或绑定禅道中的已有用例。</p>
      </div>
    </aside>

    <div className="min-w-0">
      <div className="mb-4 flex items-center justify-between gap-3">
        <h3 className="m-0 text-[14px] font-semibold text-[var(--srf-text)]">推送目标</h3>
        {zentao.binding && <span className="tone-green inline-flex items-center gap-1 rounded-full border border-[var(--srf-tone-border)] bg-[var(--srf-tone-bg)] px-2 py-0.5 text-[12px] leading-[18px] text-[var(--srf-tone-text)]"><CheckOutlined />已绑定禅道项目</span>}
      </div>
      {!zentao.bindingsQuery.isLoading && !zentao.binding && <Alert showIcon type="info" title="当前项目尚未绑定禅道项目，请先在项目设置中完成禅道绑定" />}
      <Form
        form={form}
        layout="vertical"
        initialValues={values ?? { productId: 1, moduleId: 0 }}
        onFinish={flow.actions.loadPreview}
        onFinishFailed={({ errorFields }) => {
          if (errorFields.some(field => field.name[0] === 'productId' || field.name[0] === 'moduleId')) target.setAdvancedOpen(true)
        }}
      >
        <Form.Item name="executionId" label="禅道执行" extra="用例将写入该执行；切换执行后需重新选择需求。" rules={[{ required: true, type: 'number', message: '请选择禅道执行' }]}>
          <Select
            aria-label="禅道执行"
            placeholder="选择禅道执行"
            loading={zentao.executionsQuery.isLoading}
            options={executionOptions}
            disabled={flow.busy || !zentao.binding}
            showSearch
            optionFilterProp="label"
            onChange={() => form.setFieldValue('storyId', undefined)}
          />
        </Form.Item>
        <Form.Item name="storyId" label="禅道需求" extra="仅显示与所选执行关联的需求。" rules={[{ required: true, type: 'number', message: '请选择禅道需求' }]}>
          <Select
            aria-label="禅道需求"
            placeholder="选择禅道需求"
            loading={zentao.storiesQuery.isLoading}
            options={storyOptions}
            disabled={flow.busy || !target.watchedExecution}
            showSearch
            optionFilterProp="label"
          />
        </Form.Item>
        <div className="mt-1 border-t border-dashed border-x-0 border-b-0 border-[var(--srf-card-border)] pt-3">
          <button
            type="button"
            aria-expanded={target.advancedOpen}
            onClick={() => target.setAdvancedOpen(current => !current)}
            className="flex w-full items-center gap-1.5 border-0 bg-transparent p-0 text-left text-[12px] text-[var(--srf-text-secondary)]"
          >
            <RightOutlined className={cx('text-[12px] transition-transform', target.advancedOpen && 'rotate-90')} />
            <span>产品与模块</span>
            <span className="ml-1 text-[12px] text-[var(--srf-text-muted)]">产品 #{target.productIdValue} · 模块 #{target.moduleIdValue}</span>
            <span className="ml-auto text-[11px] text-[var(--srf-text-muted)] max-narrow-sm:hidden">通常无需修改</span>
          </button>
          <div className={target.advancedOpen ? 'mt-3' : 'hidden'}>
            <div className="grid grid-cols-2 gap-3">
              <Form.Item name="productId" label="产品 ID" className="mb-0" rules={[{ required: true, type: 'number', min: 1, message: '请输入大于 0 的产品 ID' }]}>
                <InputNumber min={1} precision={0} disabled={flow.busy} />
              </Form.Item>
              <Form.Item name="moduleId" label="模块 ID" className="mb-0">
                <InputNumber min={0} precision={0} disabled={flow.busy} />
              </Form.Item>
            </div>
            <p className="mt-1.5 mb-0 text-[12px] leading-[18px] text-[var(--srf-text-secondary)]">一般保持默认；仅当禅道产品或模块映射特殊时再调整。</p>
          </div>
        </div>
      </Form>
    </div>
  </div>
}

/** 桌面宽度下让列按百分比收缩，只有小屏才保留横向滚动，避免空表也出现滚动条。 */
function useCompactTable() {
  const [compact, setCompact] = useState(
    () => typeof window !== 'undefined'
      && typeof window.matchMedia === 'function'
      && window.matchMedia('(max-width: 640px)').matches,
  )
  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return
    const media = window.matchMedia('(max-width: 640px)')
    const update = () => setCompact(media.matches)
    update()
    media.addEventListener('change', update)
    return () => media.removeEventListener('change', update)
  }, [])
  return compact
}

function PushTargetBar({ target, values, busy, extra, onRefresh, onModify }: {
  target: CasePushTargetState
  values: TargetValues | null
  busy: boolean
  extra?: ReactNode
  onRefresh: () => void
  onModify: () => void
}) {
  return <div className="flex flex-wrap items-center justify-between gap-3 rounded-[var(--srf-radius-control)] border border-[var(--srf-card-border)] bg-[var(--srf-list-header-bg)] px-3 py-2">
    <ChipRow>
      <TargetChip label="执行">{target.executionText}</TargetChip>
      <TargetChip label="需求">{target.storyText}</TargetChip>
      <span className="px-1 text-[12px] text-[var(--srf-text-muted)]">产品 #{values?.productId} · 模块 #{values?.moduleId}</span>
    </ChipRow>
    <div className="flex flex-wrap items-center justify-end gap-2.5">
      {extra}
      <Button type="link" size="small" disabled={busy} onClick={onRefresh}>重新预览</Button>
      <Button type="link" size="small" disabled={busy} onClick={onModify}>修改目标</Button>
    </div>
  </div>
}

function ReviewBlock({ review, owner, busy, onClose, onConfirm }: {
  review: CasePushPreviewItem | null
  owner: boolean
  busy: boolean
  onClose: () => void
  onConfirm: (item: CasePushPreviewItem, body: CasePushReconcilePayload) => void
}) {
  if (!review) return null
  return <CasePushReview key={review.caseId} item={review} owner={owner} busy={busy} onClose={onClose} onConfirm={body => onConfirm(review, body)} />
}

function StepStack({ children }: { children: ReactNode }) {
  return <div className="flex flex-col gap-3">{children}</div>
}

export function CasePushPreviewStep({ target, flow }: { target: CasePushTargetState; flow: CasePushFlowState }) {
  const items = flow.items ?? []
  const compactTable = useCompactTable()
  const stats = summarizeChoices(items, flow.choices)
  const columns = previewColumns({
    choices: flow.choices,
    busy: flow.busy,
    attempted: flow.attempted,
    onChoice: (caseId, value) => flow.setChoices(current => ({ ...current, [caseId]: value })),
    onReview: flow.actions.openReview,
  })
  return <StepStack>
    {flow.feedback && <Alert showIcon type={flow.blocked ? 'warning' : 'info'} title={flow.blocked ? '推送未全部完成' : '推送结果'} description={flow.feedback} />}
    <PushTargetBar target={target} values={target.values} busy={flow.busy} onRefresh={flow.actions.refreshPreview} onModify={flow.actions.modifyTarget} />
    <ChipRow>
      <StatusChip tone="neutral">共 {items.length} 条</StatusChip>
      <StatusChip tone="new">新建 {stats.new}</StatusChip>
      <StatusChip tone="update">更新 {stats.update}</StatusChip>
      <StatusChip tone="bind">绑定 {stats.bind}</StatusChip>
      {stats.missing > 0 && <StatusChip tone="neutral">待选择 {stats.missing}</StatusChip>}
      {stats.pending > 0 && <StatusChip tone="warning">待核对 {stats.pending}</StatusChip>}
      <span className="ml-auto inline-flex items-center gap-1 text-[11px] text-[var(--srf-text-muted)] max-narrow-sm:ml-0"><InfoCircleOutlined />同名用例建议绑定，也可逐条改为新建</span>
    </ChipRow>
    {flow.restoreRequired && <Alert showIcon type="warning" title="数据库恢复后的远端核对" description={<Checkbox checked={flow.restoreConfirmed} disabled={flow.busy || flow.attempted || !flow.owner} onChange={event => flow.setRestoreConfirmed(event.target.checked)}>项目所有者确认：已核对这些用例在恢复前的远端写入及当前选择。</Checkbox>} />}
    {flow.blocked && <Alert showIcon type="warning" title="存在未决写入，暂不能推送" description="关闭或刷新页面不会解除锁定。请在对应行核对原操作结果。" />}
    <Table<CasePushPreviewItem> tableLayout="fixed" rowKey="caseId" pagination={false} dataSource={items.slice((flow.page - 1) * flow.pageSize, flow.page * flow.pageSize)} scroll={compactTable ? { x: 760 } : undefined} columns={columns} />
    <ReviewBlock review={flow.review} owner={flow.owner} busy={flow.busy} onClose={flow.actions.closeReview} onConfirm={flow.actions.reconcileItem} />
  </StepStack>
}

export function CasePushResultStep({ target, flow }: { target: CasePushTargetState; flow: CasePushFlowState }) {
  const items = flow.items ?? []
  const compactTable = useCompactTable()
  const summary = summarizeResult(items, flow.choices, flow.importedCount)
  const columns = resultColumns({ busy: flow.busy, onReview: flow.actions.openReview })
  const retry = flow.attempted && (flow.blocked || summary.incompleteCount > 0)
  return <StepStack>
    {flow.feedback && (flow.blocked || summary.incompleteCount > 0) && <Alert showIcon type="warning" title="推送未全部完成" description={flow.feedback} />}
    <PushTargetBar
      target={target}
      values={target.values}
      busy={flow.busy}
      extra={retry ? <Button size="small" disabled={flow.busy || flow.blocked} onClick={flow.actions.submit}>用原请求查询／重试</Button> : undefined}
      onRefresh={flow.actions.refreshPreview}
      onModify={flow.actions.modifyTarget}
    />
    <div className="tone-green flex flex-wrap items-center gap-3.5 rounded-[var(--srf-radius-card)] border border-[var(--srf-tone-border)] bg-[var(--srf-tone-bg)] px-4 py-3.5">
      <span className="grid h-9 w-9 flex-none place-items-center rounded-full bg-[var(--srf-card)] text-[var(--srf-tone-text)]">
        {flow.importedCount > 0 ? <CheckOutlined /> : <InfoCircleOutlined />}
      </span>
      <div className="min-w-0">
        <h3 className="m-0 text-[14px] font-semibold text-[var(--srf-text)]">{summary.resultTitle}</h3>
        <p className="mt-0.5 mb-0 text-[12px] leading-[18px] text-[var(--srf-text-secondary)]">{target.executionText} · {target.storyText} · {summary.unsettledText}</p>
      </div>
      <div className="ml-auto flex flex-wrap items-center gap-4 max-narrow-sm:ml-0">
        <span className="flex flex-col text-right max-narrow-sm:text-left">
          <b className="text-[17px] font-semibold leading-[22px] tabular-nums text-[var(--srf-text)]">{summary.successNew}</b>
          <span className="text-[11px] text-[var(--srf-text-secondary)]">新建</span>
        </span>
        <span className="flex flex-col text-right max-narrow-sm:text-left">
          <b className="text-[17px] font-semibold leading-[22px] tabular-nums text-[var(--srf-text)]">{summary.successUpdate}</b>
          <span className="text-[11px] text-[var(--srf-text-secondary)]">更新</span>
        </span>
        {summary.pendingCount > 0 && <span className="tone-amber flex flex-col text-right max-narrow-sm:text-left">
          <b className="text-[17px] font-semibold leading-[22px] tabular-nums text-[var(--srf-tone-text)]">{summary.pendingCount}</b>
          <span className="text-[11px] text-[var(--srf-text-secondary)]">待核对</span>
        </span>}
        {summary.incompleteCount > 0 && <span className="tone-red flex flex-col text-right max-narrow-sm:text-left">
          <b className="text-[17px] font-semibold leading-[22px] tabular-nums text-[var(--srf-tone-text)]">{summary.incompleteCount}</b>
          <span className="text-[11px] text-[var(--srf-text-secondary)]">未完成</span>
        </span>}
      </div>
    </div>
    <Table<CasePushPreviewItem> tableLayout="fixed" rowKey="caseId" pagination={false} dataSource={items.slice((flow.page - 1) * flow.pageSize, flow.page * flow.pageSize)} scroll={compactTable ? { x: 760 } : undefined} columns={columns} />
    <ReviewBlock review={flow.review} owner={flow.owner} busy={flow.busy} onClose={flow.actions.closeReview} onConfirm={flow.actions.reconcileItem} />
  </StepStack>
}
