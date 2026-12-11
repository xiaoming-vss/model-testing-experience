import { CopyOutlined, FileAddOutlined, HistoryOutlined, PlusOutlined, ReloadOutlined } from '@ant-design/icons'
import { Alert, Button, Spin, Tag } from 'antd'
import { ListPagination } from '@/shared/components/ListPagination'
import { getErrorMessage } from '@/utils/format'
import type { LegacySeedList, LegacySeedSummary } from '../api/interfaceConfig.api'
import styles from '../styles/interface-config-workspace.module.css'

type Props = {
  data?: LegacySeedList
  page: number
  pageSize: number
  loading: boolean
  error: unknown
  canWrite: boolean
  canGenerate: boolean
  hasWritePermission: boolean
  unifiedEnabled: boolean
  matchEnabled: boolean
  busy: boolean
  running: boolean
  compact?: boolean
  onPageChange: (page: number, pageSize: number) => void
  onRetry: () => void
  onCopy: (item: LegacySeedSummary) => void
  onCapture: (item: LegacySeedSummary) => void
  onCreateEmpty: () => void
  onOpenLibrary: () => void
  onViewMatch?: (item: LegacySeedSummary) => void
}

function LegacyRow({
  item,
  canWrite,
  canGenerate,
  disabled,
  onCopy,
  onCapture,
  onViewMatch,
}: {
  item: LegacySeedSummary
  canWrite: boolean
  canGenerate: boolean
  disabled: boolean
  onCopy: (item: LegacySeedSummary) => void
  onCapture: (item: LegacySeedSummary) => void
  onViewMatch?: (item: LegacySeedSummary) => void
}) {
  const isConfirmed = item.kind === 'confirmed_match'
  const label = isConfirmed ? `确认 ${item.confirmationId ?? ''}` : `任务 ${item.taskId}`
  return (
    <li className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-(--srf-card-border) bg-(--srf-card) px-3.5 py-2.5">
      <div className="min-w-0 flex-1 space-y-1">
        <div className={styles.itemHead}>
          <Tag className="m-0" color={isConfirmed ? 'processing' : 'default'}>
            {isConfirmed ? '历史匹配确认' : '历史手工配置'}
          </Tag>
          <strong className="font-mono text-xs text-(--srf-text) [overflow-wrap:anywhere]">{label}</strong>
          <span className={styles.sourcePill}>{item.interfaceCount} 个接口</span>
        </div>
        <div className="flex flex-wrap items-center gap-2 text-[11.5px] text-(--srf-text-secondary)">
          {isConfirmed ? <span className="font-mono [overflow-wrap:anywhere]">归属任务 {item.taskId}</span> : null}
          <span className="font-mono text-(--srf-text-muted)">令牌 {item.seedToken.slice(0, 12)}</span>
        </div>
      </div>
      <div className="flex shrink-0 flex-wrap items-center gap-1.5">
        {isConfirmed && onViewMatch ? (
          <Button size="small" icon={<HistoryOutlined aria-hidden />} disabled={disabled}
            onClick={() => onViewMatch(item)}>
            查看历史匹配
          </Button>
        ) : null}
        {canGenerate ? (
          <Button size="small" icon={<ReloadOutlined aria-hidden />} disabled={disabled}
            onClick={() => onCapture(item)}>
            以此来源捕获
          </Button>
        ) : null}
        {canWrite ? (
          <Button type="primary" size="small" icon={<CopyOutlined aria-hidden />} disabled={disabled}
            onClick={() => onCopy(item)}>
            复制为新候选
          </Button>
        ) : null}
      </div>
    </li>
  )
}

export function LegacySourcesPanel({
  data,
  page,
  pageSize,
  loading,
  error,
  canWrite,
  canGenerate,
  hasWritePermission,
  unifiedEnabled,
  matchEnabled,
  busy,
  running,
  compact = false,
  onPageChange,
  onRetry,
  onCopy,
  onCapture,
  onCreateEmpty,
  onOpenLibrary,
  onViewMatch,
}: Props) {
  const items = data?.items ?? []
  const total = data?.total ?? 0
  const actionDisabled = busy || running
  const writeNotice = !hasWritePermission
    ? '当前账号仅有只读权限，可查看历史来源列表，无法复制为新候选或发起自动捕获。'
    : !unifiedEnabled
      ? '统一接口配置写入已关闭，当前仅支持只读查看历史来源；请联系管理员开启统一配置写入。'
      : !matchEnabled
        ? '自动捕获暂未启用或当前账号无执行权限；仍可显式复制任意历史来源、从空新建或从项目接口库手动添加。'
        : undefined

  return (
    <section className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto bg-(--app-shell-bg) p-4" aria-label="多份历史接口配置来源">
      <Alert
        type="info"
        showIcon
        title="检测到多份历史接口配置，请显式选择来源或新建清单"
        description={
          writeNotice ??
          '系统不会自动合并或默认选用其中一份历史配置，隐式自动捕获已暂停。请选择一份精确历史来源复制为新候选、以此来源发起捕获，或显式从空新建并手动选接口。'
        }
      />

      {!compact && canWrite ? (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-(--srf-card-border) bg-(--srf-card) px-3.5 py-2.5">
          <div className="text-xs text-(--srf-text-secondary)">
            不沿用历史来源时，可直接建立空白统一清单或从项目接口库挑选接口：
          </div>
          <div className={styles.itemHead}>
            <Button size="small" icon={<FileAddOutlined aria-hidden />} disabled={actionDisabled} onClick={onCreateEmpty}>
              从空新建清单
            </Button>
            <Button size="small" icon={<PlusOutlined aria-hidden />} disabled={actionDisabled} onClick={onOpenLibrary}>
              从接口库手动添加
            </Button>
          </div>
        </div>
      ) : null}

      {error ? (
        <Alert
          type="error"
          showIcon
          title={`读取历史接口来源失败：${getErrorMessage(error)}`}
          action={<Button size="small" onClick={onRetry}>重试读取</Button>}
        />
      ) : null}

      {loading ? (
        <div className="flex min-h-[180px] items-center justify-center"><Spin /></div>
      ) : items.length ? (
        <ul className="m-0 grid list-none gap-2 p-0" aria-label="历史接口来源列表">
          {items.map(item => (
            <LegacyRow
              key={`${item.kind}:${item.confirmationId ?? item.taskId}`}
              item={item}
              canWrite={canWrite}
              canGenerate={canGenerate}
              disabled={actionDisabled}
              onCopy={onCopy}
              onCapture={onCapture}
              onViewMatch={onViewMatch}
            />
          ))}
        </ul>
      ) : !error ? (
        <div className="rounded-lg border border-dashed border-(--srf-card-border) bg-(--srf-card) py-8 text-center text-xs text-(--srf-text-secondary)">
          暂无历史接口来源。
        </div>
      ) : null}

      {total > 0 ? (
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-(--srf-card-border) pt-2">
          <ListPagination
            current={page}
            pageSize={pageSize}
            total={total}
            loading={loading}
            compact={compact}
            onChange={onPageChange}
          />
        </div>
      ) : null}
    </section>
  )
}
