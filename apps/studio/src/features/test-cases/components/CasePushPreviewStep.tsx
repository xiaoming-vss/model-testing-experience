import { ReloadOutlined, SearchOutlined } from '@ant-design/icons'
import { Alert, Button, Checkbox, Empty, Input, Segmented } from 'antd'
import { useEffect, useRef, useState } from 'react'
import { ListPagination } from '@/shared/components/ListPagination'
import { clampPage, footerRange, pageSlice } from '@/shared/utils/pagination'
import { notify } from '@/shared/utils/toast'
import type { CasePushTargetState } from '../hooks/useCasePushTarget'
import type { CasePushFlowState } from '../hooks/useCasePushWorkflow'
import { hasSameNameCandidates, summarizeChoices, unresolved } from '../utils/casePushModel'
import { CasePushPreviewRow } from './CasePushPreviewRow'
import { CasePushReview } from './CasePushReview'
import { pushTablePaneClass } from './casePushClasses'

type Filter = 'all' | 'candidates'
type ChoiceStats = ReturnType<typeof summarizeChoices>

export function CasePushPreviewStep({ target, flow, stats }: {
  target: CasePushTargetState
  flow: CasePushFlowState
  stats: ChoiceStats
}) {
  const items = flow.items ?? []
  const [query, setQuery] = useState('')
  const [scope, setScope] = useState<Filter>()
  const scroll = useRef<HTMLDivElement>(null)
  const candidates = items.filter(hasSameNameCandidates)
  const filter = candidates.length ? scope ?? 'candidates' : 'all'
  const undecided = candidates.filter(item => !unresolved(item.operation) && flow.choices[item.caseId] === undefined)
  const firstUnresolved = items.find(item => unresolved(item.operation))
  const pool = filter === 'candidates' ? candidates : items
  const keyword = query.trim().toLowerCase()
  const filtered = filter === 'all' && keyword ? pool.filter(item => item.title.toLowerCase().includes(keyword)) : pool
  const current = clampPage(flow.page, filtered.length, flow.pageSize)
  const pageItems = pageSlice(filtered, current, flow.pageSize)
  const remoteProject = target.zentao.binding?.remoteNameSnapshot
    || (target.zentao.remoteProjectId ? `禅道项目 #${target.zentao.remoteProjectId}` : '')

  useEffect(() => {
    if (scroll.current) scroll.current.scrollTop = 0
  }, [current, filter, flow.pageSize, flow.items, flow.review, query])

  function changeFilter(next: Filter) {
    setScope(next)
    flow.setPage(1)
  }

  function createUndecided() {
    flow.setChoices(currentChoices => ({
      ...currentChoices,
      ...Object.fromEntries(undecided.filter(item => currentChoices[item.caseId] === undefined).map(item => [item.caseId, 0])),
    }))
    notify.info({ title: '已选择新建', description: `${undecided.length} 条同名用例将按新建推送。` })
  }

  return <section aria-label="预览核对" className="flex min-h-0 min-w-0 flex-auto flex-col gap-3 px-6 py-4 max-narrow-sm:gap-2 max-narrow-sm:px-4">
    <div className="shrink-0">
      <h3 className="m-0 text-base font-semibold text-[var(--srf-text)]">核对推送方式</h3>
      <p className="mt-1 mb-0 text-xs leading-[18px] [overflow-wrap:anywhere] text-[var(--srf-text-secondary)]">
        {[remoteProject, target.executionText, target.storyText].filter(Boolean).join(' · ')}
        {' · '}产品 #{target.values?.productId ?? target.productIdValue} · 模块 #{target.values?.moduleId ?? target.moduleIdValue}
      </p>
    </div>
    <dl aria-label="预计推送方式" aria-live="polite" className="m-0 grid shrink-0 grid-cols-3 divide-x divide-[var(--srf-divider)] rounded-[var(--srf-radius-control)] border border-[var(--srf-card-border)] bg-[var(--srf-hover)] py-2">
      {([{ label: '新建', value: stats.new }, { label: '更新', value: stats.update }, { label: '绑定', value: stats.bind }]).map(({ label, value }) => <div key={label} className="flex flex-wrap items-baseline justify-center gap-x-2 px-1">
        <dt className="text-xs text-[var(--srf-text-secondary)]">{label}</dt>
        <dd className="m-0 text-base font-semibold tabular-nums text-[var(--srf-text)]">{value}</dd>
      </div>)}
    </dl>
    {!flow.review && <div className="flex shrink-0 flex-wrap items-center gap-x-2 gap-y-1">
      <Segmented<Filter>
        aria-label="筛选用例"
        size="small"
        value={filter}
        onChange={changeFilter}
        options={[
          ...(candidates.length > 0 ? [{ value: 'candidates' as const, label: `同名候选 ${candidates.length}` }] : []),
          { value: 'all', label: `全部用例 ${items.length}` },
        ]}
      />
      <div className="ml-auto flex min-w-0 flex-wrap items-center gap-1 max-narrow-sm:ml-0">
        {candidates.length > 0 && <Button type="link" size="small" disabled={flow.busy || flow.attempted || !undecided.length} onClick={createUndecided}>待核对项全部新建</Button>}
        <Button type="text" size="small" icon={<ReloadOutlined />} disabled={flow.busy} onClick={flow.actions.refreshPreview}>重新预览</Button>
      </div>
      {filter === 'all' && <Input
        className="mt-1 w-full"
        allowClear
        prefix={<SearchOutlined className="text-[var(--srf-text-muted)]" />}
        placeholder="搜索用例名称"
        aria-label="搜索用例名称"
        value={query}
        onChange={event => { setQuery(event.target.value); flow.setPage(1) }}
      />}
    </div>}
    <div ref={scroll} tabIndex={0} role="region" aria-label={flow.review ? '核对未决用例' : '用例核对列表'} className={`${pushTablePaneClass} max-h-[360px] overscroll-contain rounded-[var(--srf-radius-control)] border border-[var(--srf-card-border)]`}>
      {flow.feedback && <Alert showIcon type={flow.blocked ? 'warning' : 'info'} className="m-3" title={flow.blocked ? '推送未全部完成' : '推送结果'} description={flow.feedback} />}
      {flow.restoreRequired && <Alert showIcon type="warning" className="m-3" title="数据库恢复后的远端核对" description={<Checkbox checked={flow.restoreConfirmed} disabled={flow.busy || flow.attempted || !flow.owner} onChange={event => flow.setRestoreConfirmed(event.target.checked)}>项目所有者确认：已核对这些用例在恢复前的远端写入及当前选择。</Checkbox>} />}
      {firstUnresolved && !flow.review && <Alert showIcon type="warning" className="m-3" title="存在未决写入，暂不能推送" description={<>
        关闭或刷新页面不会解除锁定。请核对原操作结果。
        <Button type="link" size="small" disabled={flow.busy} onClick={() => flow.actions.openReview(firstUnresolved)}>核对未决用例</Button>
      </>} />}
      {flow.review
        ? <div className="p-3">
            <CasePushReview key={flow.review.caseId} item={flow.review} owner={flow.owner} busy={flow.busy} onClose={flow.actions.closeReview} onConfirm={body => flow.actions.reconcileItem(flow.review!, body)} />
          </div>
        : pageItems.length > 0
          ? <ul className="m-0 list-none divide-y divide-[var(--app-list-row-border)] p-0">
              {pageItems.map(item => <CasePushPreviewRow key={item.caseId} item={item} flow={flow} />)}
            </ul>
          : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={items.length ? '没有匹配的用例' : '没有可推送的用例'} />}
    </div>
    {!flow.review && filtered.length > 0 && <div className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-1">
      <span className="text-xs tabular-nums text-[var(--srf-text-secondary)]">{footerRange(filtered.length, current, flow.pageSize)}</span>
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
    </div>}
  </section>
}
