import { SearchOutlined } from '@ant-design/icons'
import { Button, Input, Select, Tag } from 'antd'
import { MethodBadge } from '@/shared/components/MethodBadge'
import type { InterfaceConfigItem } from '../api/interfaceConfig.api'
import {
  captureNormalizedMethod,
  captureRepositoryLabel,
  type InterfaceCaptureFiltersState,
} from '../hooks/useInterfaceCaptureFilters'
import styles from '../styles/interface-config-workspace.module.css'

const CHIP_CLASS = `${styles.captureChip} whitespace-nowrap`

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
  const method = captureNormalizedMethod(item)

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
      <td><span className="text-xs text-(--srf-text)">{captureRepositoryLabel(item)}</span></td>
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

export function InterfaceCaptureFilterControls({ filters }: { filters: InterfaceCaptureFiltersState }) {
  return (
    <>
      <div className="inline-flex max-w-full shrink-0 flex-wrap items-center gap-1" role="group" aria-label="按来源筛选">
        <button type="button" className={CHIP_CLASS} aria-pressed={filters.sourceFilter === 'all'}
          onClick={() => filters.setSourceFilter('all')}>全部 {filters.totalCount}</button>
        <button type="button" className={CHIP_CLASS} aria-pressed={filters.sourceFilter === 'automatic'}
          onClick={() => filters.setSourceFilter('automatic')}>自动捕获 {filters.autoCount}</button>
        <button type="button" className={CHIP_CLASS} aria-pressed={filters.sourceFilter === 'manual'}
          onClick={() => filters.setSourceFilter('manual')}>手动添加 {filters.manualCount}</button>
      </div>
      <Input type="search" size="small" allowClear prefix={<SearchOutlined aria-hidden />} aria-label="搜索接口"
        placeholder="搜索接口名称、路径、仓库或理由" value={filters.query} onChange={event => filters.setQuery(event.target.value)}
        className="w-auto min-w-[160px] max-w-[260px] flex-[1_1_180px]" />
      <Select size="small" aria-label="HTTP Method 筛选" value={filters.methodFilter} onChange={filters.setMethodFilter}
        options={filters.methodOptions} className="w-[104px] shrink-0" />
      <Select size="small" aria-label="所属仓库筛选" value={filters.activeRepositoryFilter} onChange={filters.setRepositoryFilter}
        options={filters.repositoryOptions} className="w-[152px] max-w-full shrink-0" />
    </>
  )
}

export function InterfaceCaptureList({
  items, hasFilters, expandedIds, canRemove, restoredId, restoredLabel, onToggleEvidence, onResetFilters, onRemove,
}: {
  items: InterfaceConfigItem[]
  hasFilters: boolean
  expandedIds: Record<string, boolean>
  canRemove: boolean
  restoredId?: string
  restoredLabel?: string
  onToggleEvidence: (interfaceId: string) => void
  onResetFilters: () => void
  onRemove: (interfaceId: string) => void
}) {
  return (
    <div className="min-h-0 flex-1 overflow-auto px-3.5 py-2.5">
      {items.length ? (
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
            {items.map(item => (
              <CaptureListRow
                key={item.interfaceId}
                item={item}
                expanded={Boolean(expandedIds[item.interfaceId])}
                restored={restoredId === item.interfaceId}
                restoredLabel={restoredLabel}
                canRemove={canRemove}
                onToggleEvidence={onToggleEvidence}
                onRemove={onRemove}
              />
            ))}
          </tbody>
        </table>
      ) : (
        <div className="py-10 text-center text-xs text-(--srf-text-secondary)">
          <span>没有符合当前筛选条件的接口。</span>
          {hasFilters ? <Button type="link" size="small" onClick={onResetFilters}>清空筛选</Button> : null}
        </div>
      )}
    </div>
  )
}

export function CaptureWorkspaceFooter({
  showList, filteredCount, totalCount, hasList, isLoading, awaitingCurrent, hasReadError,
  isCurrentView, currentId, shownId, hasSeed, isAmbiguous = false, readOnly = false, zeroHitEmpty,
}: {
  showList: boolean
  filteredCount: number
  totalCount: number
  hasList: boolean
  isLoading: boolean
  awaitingCurrent: boolean
  hasReadError: boolean
  isCurrentView: boolean
  currentId?: string | null
  shownId?: string | null
  hasSeed: boolean
  isAmbiguous?: boolean
  readOnly?: boolean
  zeroHitEmpty: boolean
}) {
  const writeHint = readOnly ? '' : ' · 手动添加与移出即时写入'
  const versionHint = isCurrentView
    ? currentId
      ? readOnly
        ? `当前查看已采用版本 ${currentId.slice(0, 8)} · 当前为只读视图`
        : showList
          ? `当前查看已采用版本 ${currentId.slice(0, 8)}，修改将自动派生新候选`
          : `当前查看已采用版本 ${currentId.slice(0, 8)}`
      : hasSeed
        ? readOnly
          ? '当前查看历史配置 · 当前为只读视图'
          : showList ? '当前查看历史配置，修改将自动创建新候选' : '当前查看历史配置'
        : isAmbiguous
          ? readOnly ? '当前存在多份历史来源 · 当前为只读视图' : '当前存在多份历史来源'
          : readOnly ? '当前为只读视图' : '当前尚未采用接口配置'
    : shownId
      ? zeroHitEmpty
        ? `当前查看候选 ${shownId.slice(0, 8)} · 0 命中，至少手动添加 1 个接口后才可采用`
        : readOnly
          ? `当前查看候选 ${shownId.slice(0, 8)} · 当前为只读视图`
          : showList
            ? `当前查看候选 ${shownId.slice(0, 8)} · 确认清单后在右侧阶段栏点击「采用并生成接口用例」`
            : `当前查看候选 ${shownId.slice(0, 8)}`
      : readOnly ? '当前为只读视图' : '当前尚未采用接口配置'

  return (
    <footer className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-t border-(--srf-card-border) bg-(--app-list-toolbar-bg) px-4 py-2 text-[11.5px] text-(--srf-text-secondary)">
      <span>
        {showList ? (
          <>显示 <b className="text-(--srf-text)">{filteredCount}</b> / 共 <b className="text-(--srf-text)">{totalCount}</b> 个已选接口{writeHint}</>
        ) : hasList ? (
          <>共 <b className="text-(--srf-text)">{totalCount}</b> 个已选接口{writeHint}</>
        ) : isLoading ? '正在读取接口配置…'
          : awaitingCurrent ? '正在同步当前采用版本…'
            : hasReadError ? '接口配置读取失败'
              : isAmbiguous ? '存在多份历史来源'
                : '尚未生成接口清单'}
      </span>
      <span>{versionHint}</span>
    </footer>
  )
}
