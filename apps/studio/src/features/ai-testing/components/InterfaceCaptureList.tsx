import { SearchOutlined } from '@ant-design/icons'
import { Button, Input, Select, Tag } from 'antd'
import { useMemo, useState, type ReactNode } from 'react'
import { MethodBadge } from '@/shared/components/MethodBadge'
import type { InterfaceConfigItem } from '../api/interfaceConfig.api'
import styles from '../styles/interface-config-workspace.module.css'

const STANDARD_METHODS = ['GET', 'POST', 'PUT', 'PATCH', 'DELETE'] as const

type Props = {
  items: InterfaceConfigItem[]
  isCurrentView: boolean
  currentId?: string | null
  shownId?: string | null
  hasSeed?: boolean
  canRemove: boolean
  restoredId?: string
  restoredLabel?: string
  actions?: ReactNode
  notices?: ReactNode
  onRemove: (interfaceId: string) => void
}

type SourceFilter = 'all' | 'automatic' | 'manual'

function repositoryLabel(item: InterfaceConfigItem) {
  return item.softwareRepositoryName?.trim() || '未关联仓库'
}

function normalizedMethod(item: InterfaceConfigItem) {
  return item.method?.trim().toUpperCase() || ''
}

function reasonSummary(item: InterfaceConfigItem) {
  const reason = item.matchReason?.trim()
  if (reason) return reason
  return item.source === 'manual' ? '成员从接口库手动添加' : '自动捕获命中'
}

function CaptureListRow({
  item, expanded, restored, restoredLabel, canRemove, onToggleEvidence, onRemove,
}: {
  item: InterfaceConfigItem
  expanded: boolean
  restored: boolean
  restoredLabel?: string
  canRemove: boolean
  onToggleEvidence: (id: string) => void
  onRemove: (id: string) => void
}) {
  const name = item.name?.trim() || '不可用接口'
  const pathText = item.fullPath?.trim() || item.path?.trim() || item.interfaceId
  const expandable = Boolean(item.matchEvidence?.quote?.trim())
  const method = normalizedMethod(item)

  return (
    <tr className={restored ? styles.captureRowRestored : undefined}>
      <td>
        <div className={styles.itemHead}>
          {method ? <MethodBadge method={method} className={styles.methodBadge} /> : null}
          <span className={styles.interfaceName}>{name}</span>
          {restored ? <Tag className="m-0" color="processing">{restoredLabel || '已恢复'}</Tag> : null}
          {item.availability === 'unavailable' ? <Tag className="m-0" color="warning">已不可用</Tag> : null}
        </div>
        <code className="mt-0.5 block font-mono text-[11px] text-(--srf-text-secondary)">{pathText}</code>
      </td>
      <td><span className="text-xs text-(--srf-text)">{repositoryLabel(item)}</span></td>
      <td>
        <span className={styles.sourcePill} data-tone={item.source === 'automatic' ? 'accent' : 'ready'}>
          {item.source === 'automatic' ? '自动捕获' : '手动添加'}
        </span>
      </td>
      <td>
        {expandable ? (
          <button
            type="button"
            className={styles.reasonButton}
            aria-expanded={expanded}
            onClick={() => onToggleEvidence(item.interfaceId)}
          >
            {reasonSummary(item)}
            <span className="ms-1 whitespace-nowrap text-[11px] text-(--srf-accent)">
              {expanded ? '收起 ∧' : '原文 ›'}
            </span>
          </button>
        ) : (
          <span className="text-xs leading-normal text-(--srf-text-secondary)">{reasonSummary(item)}</span>
        )}
        {expandable && expanded && item.matchEvidence ? (
          <div className={styles.evidenceBox}>
            {item.matchEvidence.locator ? (
              <span className="mb-0.5 block font-mono text-[10.5px] text-(--srf-accent)">{item.matchEvidence.locator}</span>
            ) : null}
            <span>{item.matchEvidence.quote}</span>
          </div>
        ) : null}
        {item.availability === 'unavailable' ? (
          <p className="m-0 mt-1 text-[11px] text-(--app-status-warning-text)">接口定义已不可用，移出后才可采用。</p>
        ) : null}
      </td>
      {canRemove ? (
        <td className="whitespace-nowrap text-right">
          <Button type="text" size="small" danger aria-label={`移出接口 ${name}`} onClick={() => onRemove(item.interfaceId)}>
            移出
          </Button>
        </td>
      ) : null}
    </tr>
  )
}

export function InterfaceCaptureList({
  items, isCurrentView, currentId, shownId, hasSeed, canRemove, restoredId, restoredLabel, actions, notices, onRemove,
}: Props) {
  const [sourceFilter, setSourceFilter] = useState<SourceFilter>('all')
  const [query, setQuery] = useState('')
  const [methodFilter, setMethodFilter] = useState('all')
  const [repositoryFilter, setRepositoryFilter] = useState('all')
  const [expandedIds, setExpandedIds] = useState<Record<string, boolean>>({})

  const autoCount = useMemo(() => items.filter(item => item.source === 'automatic').length, [items])
  const manualCount = items.length - autoCount
  const methodOptions = useMemo(() => {
    const seen = new Set<string>(STANDARD_METHODS)
    for (const item of items) {
      const method = normalizedMethod(item)
      if (method) seen.add(method)
    }
    return [{ value: 'all', label: '全部方法' }, ...[...seen].map(value => ({ value, label: value }))]
  }, [items])
  const repositoryOptions = useMemo(() => {
    const names = [...new Set(items.map(repositoryLabel))].sort((a, b) => a.localeCompare(b, 'zh-CN'))
    return [{ value: 'all', label: '全部仓库' }, ...names.map(value => ({ value, label: value }))]
  }, [items])
  const activeRepositoryFilter = repositoryFilter !== 'all' && !repositoryOptions.some(opt => opt.value === repositoryFilter)
    ? 'all' : repositoryFilter

  const filtered = useMemo(() => {
    const needle = query.trim().toLocaleLowerCase()
    return items.filter(item => {
      if (sourceFilter !== 'all' && item.source !== sourceFilter) return false
      if (methodFilter !== 'all' && normalizedMethod(item) !== methodFilter) return false
      if (activeRepositoryFilter !== 'all' && repositoryLabel(item) !== activeRepositoryFilter) return false
      if (!needle) return true
      return [
        item.name, item.fullPath, item.path, item.method, item.softwareRepositoryName,
        item.matchReason, item.matchEvidence?.locator, item.matchEvidence?.quote, item.interfaceId,
      ].some(field => field?.toLocaleLowerCase().includes(needle))
    })
  }, [items, sourceFilter, methodFilter, activeRepositoryFilter, query])

  const hasFilters = sourceFilter !== 'all' || methodFilter !== 'all' || activeRepositoryFilter !== 'all' || Boolean(query.trim())
  const versionHint = isCurrentView
    ? currentId
      ? '当前查看已采用版本，修改将自动派生新候选'
      : hasSeed
        ? '当前查看历史配置，修改将自动创建新候选'
        : '确认清单后在右侧阶段栏点击「采用并生成接口用例」'
    : shownId
      ? `当前查看候选 ${shownId.slice(0, 8)} · 确认清单后在右侧阶段栏点击「采用并生成接口用例」`
      : '确认清单后在右侧阶段栏点击「采用并生成接口用例」'

  return (
    <>
      <div
        role="toolbar"
        aria-label="接口清单筛选与操作"
        className="flex shrink-0 flex-wrap items-center gap-2 border-b border-(--srf-divider) bg-(--app-list-toolbar-bg) px-4 py-2"
      >
        <div className="inline-flex max-w-full shrink-0 flex-wrap items-center gap-1" role="group" aria-label="按来源筛选">
          <button type="button" className={styles.captureChip} aria-pressed={sourceFilter === 'all'}
            onClick={() => setSourceFilter('all')}>全部 {items.length}</button>
          <button type="button" className={styles.captureChip} aria-pressed={sourceFilter === 'automatic'}
            onClick={() => setSourceFilter('automatic')}>自动捕获 {autoCount}</button>
          <button type="button" className={styles.captureChip} aria-pressed={sourceFilter === 'manual'}
            onClick={() => setSourceFilter('manual')}>手动添加 {manualCount}</button>
        </div>
        <Input type="search" size="small" allowClear prefix={<SearchOutlined aria-hidden />} aria-label="搜索接口"
          placeholder="搜索接口名称、路径、仓库或理由" value={query} onChange={event => setQuery(event.target.value)}
          className="w-auto min-w-[160px] max-w-[260px] flex-[1_1_180px]" />
        <Select size="small" aria-label="HTTP Method 筛选" value={methodFilter} onChange={setMethodFilter}
          options={methodOptions} className="w-[104px] shrink-0" />
        <Select size="small" aria-label="所属仓库筛选" value={activeRepositoryFilter} onChange={setRepositoryFilter}
          options={repositoryOptions} className="w-[152px] max-w-full shrink-0" />
        {actions ? (
          <div className="ms-auto flex max-w-full shrink-0 flex-wrap items-center justify-end gap-2">
            {actions}
          </div>
        ) : null}
      </div>
      {notices}

      <div className="min-h-0 flex-1 overflow-auto px-3.5 py-2.5">
        {filtered.length ? (
          <table className={styles.captureTable} aria-label="已捕获接口清单">
            <thead>
              <tr>
                <th className={canRemove ? 'w-[35%]' : 'w-[39%]'}>接口名称与路径</th>
                <th className="w-[17%]">所属仓库</th>
                <th className="w-[11%]">来源</th>
                <th className={canRemove ? 'w-[28%]' : 'w-[33%]'}>命中理由（点击原文）</th>
                {canRemove ? <th className={`w-[9%] ${styles.actionHeader}`}>操作</th> : null}
              </tr>
            </thead>
            <tbody>
              {filtered.map(item => (
                <CaptureListRow
                  key={item.interfaceId}
                  item={item}
                  expanded={Boolean(expandedIds[item.interfaceId])}
                  restored={restoredId === item.interfaceId}
                  restoredLabel={restoredLabel}
                  canRemove={canRemove}
                  onToggleEvidence={id => setExpandedIds(prev => ({ ...prev, [id]: !prev[id] }))}
                  onRemove={onRemove}
                />
              ))}
            </tbody>
          </table>
        ) : (
          <div className="py-10 text-center text-xs text-(--srf-text-secondary)">
            <span>没有符合当前筛选条件的接口。</span>
            {hasFilters ? (
              <Button type="link" size="small" onClick={() => {
                setSourceFilter('all'); setQuery(''); setMethodFilter('all'); setRepositoryFilter('all')
              }}>清空筛选</Button>
            ) : null}
          </div>
        )}
      </div>

      <footer className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-t border-(--srf-card-border) bg-(--app-list-toolbar-bg) px-4 py-2 text-[11.5px] text-(--srf-text-secondary)">
        <span>
          显示 <b className="text-(--srf-text)">{filtered.length}</b> / 共 <b className="text-(--srf-text)">{items.length}</b> 个已选接口 · 手动添加与移出即时写入
        </span>
        <span>{versionHint}</span>
      </footer>
    </>
  )
}
