import { InfoCircleOutlined, ReloadOutlined, SearchOutlined } from '@ant-design/icons'
import { Alert, Button, Checkbox, Input, Table } from 'antd'
import { useEffect, useMemo, useState } from 'react'
import { ListPagination } from '@/shared/components/ListPagination'
import { notify } from '@/shared/utils/toast'
import { footerRange, pageSlice, clampPage } from '@/shared/utils/pagination'
import { cx } from '@/shared/utils/cx'
import type { CasePushPreviewItem } from '../types'
import type { CasePushTargetState } from '../hooks/useCasePushTarget'
import type { CasePushFlowState } from '../hooks/useCasePushWorkflow'
import { summarizeChoices, unresolved } from '../utils/casePushModel'
import { useCompactTable } from '../hooks/useCompactTable'
import { CasePushReview } from './CasePushReview'
import { previewColumns } from './casePushColumns'
import {
  pushRailClass,
  pushRailDotClass,
  pushRailFieldsClass,
  pushRailLabelClass,
  pushRailNoteClass,
  pushRailNoteIconClass,
  pushRailSectionClass,
  pushRailSourceClass,
  pushRailStatRowClass,
  pushRailStatValueClass,
  pushRailStrongClass,
  pushRailTermClass,
  pushRailValueClass,
  pushTablePaneClass,
  pushWorkspaceClass,
} from './casePushClasses'
import pushStyles from '../styles/case-push.module.css'

type ChoiceStats = ReturnType<typeof summarizeChoices>
type Filter = 'all' | 'candidates'

function PreviewRail({ target, count, sourceLabel, projectName, stats, onModify }: {
  target: CasePushTargetState
  count: number
  sourceLabel: string
  projectName: string
  stats: ChoiceStats
  onModify: () => void
}) {
  const total = Math.max(1, stats.new + stats.update + stats.bind + stats.missing + stats.pending)
  const segment = (value: number, tone: string) => value > 0
    ? <i className={cx(tone, 'h-full bg-[var(--srf-tone-text)]')} style={{ width: `${value / total * 100}%` }} />
    : null
  return <aside className={pushRailClass}>
    <section>
      <p className={pushRailLabelClass}>本次导入</p>
      <div className="mt-1.5 flex items-baseline gap-2">
        <strong className="text-[44px] font-semibold leading-none tracking-[-0.03em] tabular-nums text-[var(--srf-text)]">{count}</strong>
        <span className="text-[13px] text-[var(--srf-text-muted)]">条用例</span>
      </div>
      <p className="mt-2.5 text-[12px] leading-[18px] text-[var(--srf-text-muted)]">来源 <b className={pushRailSourceClass}>{sourceLabel}</b></p>
      <p className="mt-0.5 text-[12px] leading-[18px] text-[var(--srf-text-muted)]">项目 <b className={pushRailSourceClass}>{projectName}</b></p>
    </section>
    <section className={pushRailSectionClass}>
      <p className="m-0 flex items-center gap-2 text-[12px] font-semibold tracking-[0.04em] text-[var(--srf-text-muted)]">
        推送目标
        <span className="tone-green ml-auto inline-flex items-center gap-1.5 text-[12px] font-medium tracking-normal text-[var(--srf-tone-text)]">
          <i className={pushRailDotClass} aria-hidden="true" />已绑定
        </span>
      </p>
      <dl className={pushRailFieldsClass}>
        <div className="grid grid-cols-[44px_minmax(0,1fr)] gap-2.5 border-b border-dashed border-[var(--srf-divider)] py-2 last:border-b-0">
          <dt className={pushRailTermClass}>执行</dt>
          <dd className={pushRailValueClass} title={target.executionText}>{target.executionText}</dd>
        </div>
        <div className="grid grid-cols-[44px_minmax(0,1fr)] gap-2.5 border-b border-dashed border-[var(--srf-divider)] py-2 last:border-b-0">
          <dt className={pushRailTermClass}>需求</dt>
          <dd className={pushRailValueClass} title={target.storyText}>{target.storyText}</dd>
        </div>
        <div className="grid grid-cols-[44px_minmax(0,1fr)] gap-2.5 py-2">
          <dt className={pushRailTermClass}>产品</dt>
          <dd className={pushRailValueClass}>产品 #{target.values?.productId ?? target.productIdValue} · 模块 #{target.values?.moduleId ?? target.moduleIdValue}</dd>
        </div>
      </dl>
      <button type="button" className="mt-1 inline-flex min-h-7 items-center gap-1.5 border-0 bg-transparent p-0 text-[12px] font-medium text-[var(--srf-accent)]" onClick={onModify}>修改目标</button>
    </section>
    <section className={pushRailSectionClass}>
      <p className={pushRailLabelClass}>写入方式</p>
      <div className="mt-2.5 flex h-[7px] overflow-hidden rounded-full bg-[var(--srf-track)]" aria-hidden="true">
        {segment(stats.new, 'tone-blue')}
        {segment(stats.update, 'tone-purple')}
        {segment(stats.bind, 'tone-green')}
        {segment(stats.pending, 'tone-amber')}
        {segment(stats.missing, 'tone-slate')}
      </div>
      <ul className="mt-2.5 grid gap-1.5 text-[12px] leading-[18px] text-[var(--srf-text-muted)]">
        <li className={pushRailStatRowClass}><i className="tone-blue h-1.5 w-1.5 rounded-full bg-[var(--srf-tone-text)]" />新建<b className={pushRailStatValueClass}>{stats.new}</b></li>
        <li className={pushRailStatRowClass}><i className="tone-purple h-1.5 w-1.5 rounded-full bg-[var(--srf-tone-text)]" />更新<b className={pushRailStatValueClass}>{stats.update}</b></li>
        <li className={pushRailStatRowClass}><i className="tone-green h-1.5 w-1.5 rounded-full bg-[var(--srf-tone-text)]" />绑定<b className={pushRailStatValueClass}>{stats.bind}</b></li>
        {stats.pending > 0 && <li className={pushRailStatRowClass}><i className="tone-amber h-1.5 w-1.5 rounded-full bg-[var(--srf-tone-text)]" />待核对<b className={pushRailStatValueClass}>{stats.pending}</b></li>}
        {stats.missing > 0 && <li className={pushRailStatRowClass}><i className="tone-slate h-1.5 w-1.5 rounded-full bg-[var(--srf-tone-text)]" />待选择<b className={pushRailStatValueClass}>{stats.missing}</b></li>}
      </ul>
    </section>
    <div className={pushRailNoteClass}>
      <InfoCircleOutlined className={pushRailNoteIconClass} />
      <p className="m-0"><strong className={pushRailStrongClass}>同名候选需要确认推送方式。</strong>已有稳定映射的用例按远端编号更新。</p>
    </div>
  </aside>
}

function PreviewAlerts({ flow }: { flow: CasePushFlowState }) {
  return <>
    {flow.feedback && <Alert showIcon type={flow.blocked ? 'warning' : 'info'} title={flow.blocked ? '推送未全部完成' : '推送结果'} description={flow.feedback} />}
    {flow.restoreRequired && <Alert showIcon type="warning" title="数据库恢复后的远端核对" description={<Checkbox checked={flow.restoreConfirmed} disabled={flow.busy || flow.attempted || !flow.owner} onChange={event => flow.setRestoreConfirmed(event.target.checked)}>项目所有者确认：已核对这些用例在恢复前的远端写入及当前选择。</Checkbox>} />}
    {flow.blocked && <Alert showIcon type="warning" title="存在未决写入，暂不能推送" description="关闭或刷新页面不会解除锁定。请在对应行核对原操作结果。" />}
  </>
}

export function CasePushPreviewStep({ target, flow, sourceLabel }: {
  target: CasePushTargetState
  flow: CasePushFlowState
  sourceLabel: string
}) {
  const items = useMemo(() => flow.items ?? [], [flow.items])
  const setPage = flow.setPage
  const compactTable = useCompactTable()
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState<Filter>('all')
  const stats = summarizeChoices(items, flow.choices)
  const candidateCount = items.filter(item => !item.mappedRemoteCaseId && item.candidates.length > 0).length
  const filtered = useMemo(() => {
    const keyword = query.trim().toLowerCase()
    return items.filter(item => {
      if (filter === 'candidates' && (!item.candidates.length || item.mappedRemoteCaseId)) return false
      return !keyword || item.title.toLowerCase().includes(keyword) || item.caseId.toLowerCase().includes(keyword)
    })
  }, [filter, items, query])
  const current = clampPage(flow.page, filtered.length, flow.pageSize)
  const pageItems = pageSlice(filtered, current, flow.pageSize)
  const columns = previewColumns({
    choices: flow.choices,
    busy: flow.busy,
    attempted: flow.attempted,
    onChoice: (caseId, value) => flow.setChoices(currentChoices => ({ ...currentChoices, [caseId]: value })),
    onReview: flow.actions.openReview,
  })

  useEffect(() => {
    setQuery('')
    setFilter('all')
    setPage(1)
  }, [flow.items, setPage])

  function changeFilter(next: Filter) {
    setFilter(next)
    flow.setPage(1)
  }

  function resetChoices() {
    const unbound = items.filter(item => !item.mappedRemoteCaseId && !unresolved(item.operation))
    flow.setChoices(currentChoices => ({ ...currentChoices, ...Object.fromEntries(unbound.map(item => [item.caseId, 0])) }))
    flow.setPage(1)
    notify.info({ title: '已选择新建', description: `${unbound.length} 条未绑定用例将按新建推送。` })
  }

  return <div className={pushWorkspaceClass}>
    <PreviewRail target={target} count={items.length} sourceLabel={sourceLabel} projectName={target.project?.name ?? '当前项目'} stats={stats} onModify={flow.actions.modifyTarget} />
    <section className="flex min-h-0 min-w-0 flex-col bg-[var(--srf-card)]">
      <div className="hidden items-center justify-between gap-3 border-b border-[var(--srf-card-border)] bg-[var(--srf-hover)] px-4 py-2 text-[12px] text-[var(--srf-text-muted)] max-narrow:flex">
        <span><b className="text-[15px] font-semibold text-[var(--srf-text)]">{items.length}</b> 条 · {stats.new} 新建 · {stats.update} 更新 · {stats.bind} 绑定</span>
        <button type="button" className="inline-flex min-h-7 max-w-[62%] items-center truncate border-0 bg-transparent p-0 text-[12px] text-[var(--srf-accent)]" onClick={flow.actions.modifyTarget}>{target.executionText} · {target.storyText}</button>
      </div>
      <div className="flex flex-wrap items-center gap-2.5 border-b border-[var(--srf-card-border)] px-5 py-3">
        <Input
          className="w-[260px] max-narrow-sm:w-full"
          allowClear
          prefix={<SearchOutlined className="text-[var(--srf-text-muted)]" />}
          placeholder="搜索用例标题或 ID"
          aria-label="搜索用例标题或 ID"
          value={query}
          onChange={event => { setQuery(event.target.value); flow.setPage(1) }}
        />
        <div className="inline-flex rounded-[8px] border border-[var(--srf-card-border)] bg-[var(--srf-hover)] p-0.5" role="tablist" aria-label="筛选用例">
          <button type="button" role="tab" aria-selected={filter === 'all'} onClick={() => changeFilter('all')} className={cx('inline-flex h-7 items-center gap-1.5 rounded-[6px] px-2.5 text-[12px] font-medium', filter === 'all' ? 'bg-[var(--srf-card)] text-[var(--srf-text)]' : 'text-[var(--srf-text-muted)]')}>全部 <span className="tabular-nums">{items.length}</span></button>
          <button type="button" role="tab" aria-selected={filter === 'candidates'} onClick={() => changeFilter('candidates')} className={cx('inline-flex h-7 items-center gap-1.5 rounded-[6px] px-2.5 text-[12px] font-medium', filter === 'candidates' ? 'bg-[var(--srf-card)] text-[var(--srf-text)]' : 'text-[var(--srf-text-muted)]')}>有同名候选 <span className="tabular-nums">{candidateCount}</span></button>
        </div>
        <div className="ml-auto flex items-center gap-1 max-narrow-sm:ml-0">
          <Button type="text" size="small" icon={<ReloadOutlined />} disabled={flow.busy} onClick={flow.actions.refreshPreview}>重新预览</Button>
          <Button type="text" size="small" disabled={flow.busy || flow.attempted || stats.bind + stats.missing === 0} onClick={resetChoices}>未绑定按新建</Button>
        </div>
      </div>
      {!(flow.feedback || flow.restoreRequired || flow.blocked) ? null : <div className="grid gap-2 border-b border-[var(--srf-card-border)] px-5 py-3"><PreviewAlerts flow={flow} /></div>}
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
                locale={{ emptyText: <div className="py-12 text-center text-[13px] text-[var(--srf-text-muted)]"><strong className="mb-1 block text-[14px] font-semibold text-[var(--srf-text)]">没有匹配的用例</strong>换个关键词，或切回「全部」查看全部用例。</div> }}
              />
            </div>
            <div className="flex flex-wrap items-center gap-3 border-t border-[var(--srf-card-border)] px-5 py-2.5">
              <span className="text-[12px] tabular-nums text-[var(--srf-text-muted)]">{footerRange(filtered.length, current, flow.pageSize)}</span>
              <div className="ml-auto">
                <ListPagination
                  compact
                  current={current}
                  pageSize={flow.pageSize}
                  total={filtered.length}
                  loading={flow.busy}
                  onChange={(page, size) => { flow.setPage(page); flow.setPageSize(size) }}
                />
              </div>
            </div>
          </>}
    </section>
  </div>
}
