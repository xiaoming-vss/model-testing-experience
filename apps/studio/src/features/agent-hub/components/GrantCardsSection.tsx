import { useMemo, useState } from 'react'
import { Alert, Button, Drawer, Input, Popconfirm, Select, Typography } from 'antd'
import { SearchOutlined } from '@ant-design/icons'
import { ActionButton } from '@/shared/components/ActionButton'
import { EntityCard } from '@/shared/components/EntityCard'
import { ListEmptyState } from '@/shared/components/ListEmptyState'
import { ListSurface } from '@/shared/components/ListSurface'
import { cx } from '@/shared/utils/cx'
import { entityCardGridClass } from '@/shared/utils/surfaceClasses'
import type { Grant } from '../api/agent.api'
import {
  formatAgentTime,
  grantKindLabel,
  grantStatusMeta,
  groupGrantPairs,
  isRiskOperation,
  operationLabel,
  type AgentHubSection,
} from './agentHubMeta'
import {
  agentBetweenGap2Class,
  agentBetweenGap3Class,
  agentCardBoardScrollClass,
  agentGrantIdMonoClass,
  agentRowGap1Class,
  agentRowGap2Class,
  agentRowWrapGap1Class,
  agentSecondaryTextClass,
  agentSectionSurfaceClass,
  agentStackMdClass,
  agentStackSmClass,
  agentStackXlClass,
  agentStrongTextClass,
  agentTabularMetaClass,
  agentToolbarLeftClass,
  agentToolbarRightClass,
} from './agentHubClasses'

type StatusFilter = 'all' | 'active' | 'inactive'
type KindFilter = 'all' | 'device' | 'pat'

type Props = {
  items: Grant[]
  isFetching: boolean
  isError: boolean
  enabled?: boolean
  hasMore: boolean
  page: number
  busy: boolean
  resolveProjectName: (projectId: string) => string
  onPageChange: (nextPage: number) => void
  onRefresh: () => void
  onRevoke: (grantId: string) => Promise<void>
  onNavigate: (section: AgentHubSection) => void
}

function GrantCardItem({
  grant,
  busy,
  resolveProjectName,
  onSelect,
  onRevoke,
}: {
  grant: Grant
  busy: boolean
  resolveProjectName: (projectId: string) => string
  onSelect: () => void
  onRevoke: () => Promise<void>
}) {
  const status = grantStatusMeta(grant)
  const groups = groupGrantPairs(grant.pairs, resolveProjectName)

  return (
    <EntityCard
      titleAs="h3"
      title={(
        <button
          type="button"
          className="m-0 block w-full cursor-pointer truncate border-0 bg-transparent p-0 text-left text-[15px] font-[650] leading-[22px] text-[var(--srf-text)] hover:text-[var(--srf-accent)]"
          onClick={onSelect}
          title={grant.name}
        >
          {grant.name}
        </button>
      )}
      status={<span className={cx('tp-tone-tag flex-none', status.tone)}>{status.label}</span>}
      meta={[
        { label: '凭据类型', value: grantKindLabel(grant.kind) },
        { label: '到期时间', value: formatAgentTime(grant.expiresAt) },
      ]}
      footerNote={grant.lastUsedAt ? `最近使用：${formatAgentTime(grant.lastUsedAt)}` : '尚未使用'}
      actions={(
        <div className={agentRowGap1Class}>
          <Button type="link" size="small" onClick={onSelect}>权限明细</Button>
          {!grant.revokedAt ? (
            <Popconfirm
              title={`撤销 ${grant.name} 后，关联任务无法继续访问平台。`}
              okText="确认撤销"
              cancelText="取消"
              okButtonProps={{ danger: true }}
              onConfirm={onRevoke}
            >
              <Button type="text" danger size="small" disabled={busy}>撤销</Button>
            </Popconfirm>
          ) : null}
        </div>
      )}
      onOpen={onSelect}
    >
      <div className={agentStackSmClass}>
        {groups.map(group => (
          <div key={group.projectId} className="flex items-center justify-between gap-2 text-[12px] leading-[18px]">
            <span className="min-w-0 truncate font-medium text-[var(--srf-text)]">{group.projectName}</span>
            <span className={cx('tp-tone-tag flex-none', group.hasRisk ? 'tone-amber' : 'tone-blue')}>
              {group.categoryLabels.join(' · ')} ({group.items.length})
            </span>
          </div>
        ))}
        <span className={agentGrantIdMonoClass} title={grant.grantId}>{grant.grantId}</span>
      </div>
    </EntityCard>
  )
}

function GrantDetailDrawer({
  grant,
  busy,
  resolveProjectName,
  onClose,
  onRevoke,
}: {
  grant: Grant | null
  busy: boolean
  resolveProjectName: (projectId: string) => string
  onClose: () => void
  onRevoke: (grantId: string) => Promise<void>
}) {
  const status = grant ? grantStatusMeta(grant) : null
  const groups = grant ? groupGrantPairs(grant.pairs, resolveProjectName) : []

  return (
    <Drawer
      title={grant ? grant.name : '授权详情'}
      rootClassName="tp-surface"
      open={Boolean(grant)}
      size="min(440px, 100vw)"
      onClose={onClose}
      footer={grant && !grant.revokedAt ? (
        <div className={agentBetweenGap2Class}>
          <span className={agentSecondaryTextClass}>撤销后关联任务无法继续访问平台</span>
          <Popconfirm
            title={`撤销 ${grant.name} 后，关联任务无法继续访问平台。`}
            okText="确认撤销"
            cancelText="取消"
            okButtonProps={{ danger: true }}
            onConfirm={async () => {
              await onRevoke(grant.grantId)
              onClose()
            }}
          >
            <Button danger disabled={busy}>撤销此授权</Button>
          </Popconfirm>
        </div>
      ) : null}
    >
      {grant && status ? (
        <div className={agentStackXlClass}>
          <div className={agentSectionSurfaceClass}>
            <div className={cx('mb-2', agentBetweenGap2Class)}>
              <span className="text-[12px] font-semibold text-[var(--srf-text)]">基本信息</span>
              <span className={cx('tp-tone-tag', status.tone)}>{status.label}</span>
            </div>
            <dl className="m-0 flex flex-col gap-2 text-[12px]">
              <div className="flex items-start justify-between gap-3">
                <dt className="flex-none text-[var(--srf-text-secondary)]">授权 ID</dt>
                <dd className="m-0 min-w-0 text-right">
                  <Typography.Text copyable className="break-all font-mono text-[11.5px]">{grant.grantId}</Typography.Text>
                </dd>
              </div>
              <div className={agentBetweenGap3Class}>
                <dt className="text-[var(--srf-text-secondary)]">凭据类型</dt>
                <dd className="m-0 text-[var(--srf-text)]">{grantKindLabel(grant.kind)}</dd>
              </div>
              <div className={agentBetweenGap3Class}>
                <dt className="text-[var(--srf-text-secondary)]">到期时间</dt>
                <dd className="m-0 tabular-nums text-[var(--srf-text)]">{formatAgentTime(grant.expiresAt)}</dd>
              </div>
              <div className={agentBetweenGap3Class}>
                <dt className="text-[var(--srf-text-secondary)]">最近使用</dt>
                <dd className="m-0 tabular-nums text-[var(--srf-text)]">
                  {grant.lastUsedAt ? formatAgentTime(grant.lastUsedAt) : '尚未使用'}
                </dd>
              </div>
              {grant.revokedAt ? (
                <div className={agentBetweenGap3Class}>
                  <dt className="text-[var(--srf-text-secondary)]">撤销时间</dt>
                  <dd className="m-0 tabular-nums text-[var(--srf-danger)]">{formatAgentTime(grant.revokedAt)}</dd>
                </div>
              ) : null}
            </dl>
          </div>

          <div className={agentStackMdClass}>
            <div className="text-[12.5px] font-semibold text-[var(--srf-text)]">
              已授予的项目权限（共 {grant.pairs.length} 项）
            </div>
            {groups.map(group => (
              <div key={group.projectId} className={agentSectionSurfaceClass}>
                <div className={cx('mb-2', agentBetweenGap2Class)}>
                  <span className="text-[13px] font-semibold text-[var(--srf-text)]">{group.projectName}</span>
                  <span className="text-[11.5px] tabular-nums text-[var(--srf-text-secondary)]">{group.items.length} 项</span>
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {group.items.map(item => (
                    <span
                      key={item.operation}
                      className={cx('tp-tone-tag', !item.effective ? 'tone-slate' : isRiskOperation(item.operation) ? 'tone-amber' : 'tone-blue')}
                    >
                      {operationLabel(item.operation)}{item.effective ? '' : '（不可用）'}
                    </span>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </div>
      ) : null}
    </Drawer>
  )
}

export function GrantCardsSection({
  items, isFetching, isError, enabled, hasMore, page, busy,
  resolveProjectName, onPageChange, onRefresh, onRevoke, onNavigate,
}: Props) {
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('all')
  const [kindFilter, setKindFilter] = useState<KindFilter>('all')
  const [keyword, setKeyword] = useState('')
  const [selectedId, setSelectedId] = useState<string | null>(null)

  const filtered = useMemo(() => {
    const query = keyword.trim().toLowerCase()
    return items.filter(grant => {
      if (statusFilter === 'active' && !grant.active) return false
      if (statusFilter === 'inactive' && grant.active) return false
      if (kindFilter !== 'all' && grant.kind !== kindFilter) return false
      if (!query) return true
      return grant.name.toLowerCase().includes(query)
        || grant.grantId.toLowerCase().includes(query)
        || grant.pairs.some(pair => resolveProjectName(pair.projectId).toLowerCase().includes(query))
    })
  }, [items, statusFilter, kindFilter, keyword, resolveProjectName])

  const selectedGrant = useMemo(
    () => (selectedId ? items.find(item => item.grantId === selectedId) ?? null : null),
    [items, selectedId],
  )
  const activeCount = items.filter(item => item.active).length
  const deviceCount = items.filter(item => item.active && item.kind === 'device').length
  const patCount = items.filter(item => item.active && item.kind === 'pat').length

  const statusChips: { value: StatusFilter; label: string }[] = [
    { value: 'all', label: '全部' },
    { value: 'active', label: '有效' },
    { value: 'inactive', label: '已失效/撤销' },
  ]

  const notices = (isError || enabled === false) ? (
    <div className="flex flex-col gap-2 px-4 pt-3">
      {isError ? <Alert type="error" showIcon title="无法读取授权，请检查服务状态" /> : null}
      {enabled === false ? <Alert type="warning" showIcon title="试点未启用，请联系维护者配置可信站点。仍可撤销已有授权。" /> : null}
    </div>
  ) : null

  return (
    <>
      <ListSurface
        ariaLabelledBy="agent-grants-title"
        scrollAriaBusy={isFetching}
        scrollClassName={agentCardBoardScrollClass}
        notices={notices}
        toolbar={(
          <div className="tp-list-toolbar">
            <div className={agentToolbarLeftClass}>
              <h2 id="agent-grants-title" className="tp-list-title">本人授权</h2>
              <span className="hidden text-[12px] tabular-nums text-[var(--srf-text-secondary)] xl:inline">
                有效 <strong className={agentStrongTextClass}>{activeCount}</strong>
                {' · '}设备 <strong className={agentStrongTextClass}>{deviceCount}</strong>
                {' · '}PAT <strong className={agentStrongTextClass}>{patCount}</strong>
              </span>
              <span aria-hidden="true" className="hidden h-4 w-px bg-[var(--srf-divider)] xl:inline-block" />
              <div role="group" aria-label="按授权状态筛选" className={agentRowWrapGap1Class}>
                {statusChips.map(chip => (
                  <button
                    key={chip.value}
                    type="button"
                    className={cx('tp-chip', statusFilter === chip.value && 'active')}
                    aria-pressed={statusFilter === chip.value}
                    onClick={() => setStatusFilter(chip.value)}
                  >
                    {chip.label}
                  </button>
                ))}
              </div>
              <Select
                aria-label="授权类型"
                className="w-[124px]"
                value={kindFilter}
                onChange={setKindFilter}
                options={[{ value: 'all', label: '全部类型' }, { value: 'device', label: '设备授权' }, { value: 'pat', label: 'PAT 令牌' }]}
              />
              <Input
                allowClear
                aria-label="搜索授权"
                className="w-60 max-w-full"
                prefix={<SearchOutlined />}
                placeholder="搜索名称、项目或 ID"
                value={keyword}
                onChange={event => setKeyword(event.target.value)}
              />
            </div>
            <div className={agentToolbarRightClass}>
              <ActionButton operation="refresh" loading={isFetching} onClick={onRefresh} />
            </div>
          </div>
        )}
        footer={(
          <>
            <span className={agentTabularMetaClass}>当前页显示 {filtered.length} 条（共 {items.length} 条）</span>
            <div className={agentRowGap2Class}>
              <Button size="small" disabled={page === 1} onClick={() => onPageChange(page - 1)}>上一页</Button>
              <span className={agentTabularMetaClass}>第 {page} 页</span>
              <Button size="small" disabled={!hasMore} onClick={() => onPageChange(page + 1)}>下一页</Button>
            </div>
          </>
        )}
      >
        {filtered.length === 0 ? (
          <ListEmptyState description={items.length === 0 ? '暂无签发的授权' : '没有符合筛选条件的授权'}>
            {items.length === 0 ? (
              <div className="flex flex-wrap justify-center gap-2">
                <Button onClick={() => onNavigate('device')}>前往设备码审批</Button>
                <Button type="primary" onClick={() => onNavigate('pat')}>签发 PAT</Button>
              </div>
            ) : (
              <Button onClick={() => { setStatusFilter('all'); setKindFilter('all'); setKeyword('') }}>清空筛选</Button>
            )}
          </ListEmptyState>
        ) : (
          <div className={cx('entity-card-grid', entityCardGridClass)} aria-label="授权列表">
            {filtered.map(grant => (
              <GrantCardItem
                key={grant.grantId}
                grant={grant}
                busy={busy}
                resolveProjectName={resolveProjectName}
                onSelect={() => setSelectedId(grant.grantId)}
                onRevoke={() => onRevoke(grant.grantId)}
              />
            ))}
          </div>
        )}
      </ListSurface>

      <GrantDetailDrawer
        grant={selectedGrant}
        busy={busy}
        resolveProjectName={resolveProjectName}
        onClose={() => setSelectedId(null)}
        onRevoke={onRevoke}
      />
    </>
  )
}
