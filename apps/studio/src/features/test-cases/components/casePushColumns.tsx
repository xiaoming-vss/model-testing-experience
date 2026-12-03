import type { TableProps } from 'antd'
import type { CasePushPreviewItem } from '../types'
import { unresolved } from '../utils/casePushModel'
import { CaseTitle, PendingPushReview, PushStatus } from './casePushUi'

export function resultColumns({ busy, onReview }: {
  busy: boolean
  onReview: (item: CasePushPreviewItem) => void
}): TableProps<CasePushPreviewItem>['columns'] {
  return [
    { title: '用例', key: 'title', width: '50%', ellipsis: true, render: (_, item) => <CaseTitle item={item} /> },
    {
      title: '结果',
      key: 'result',
      width: '32%',
      render: (_, item) => {
        const operation = item.operation
        if (unresolved(operation)) return <PendingPushReview item={item} busy={busy} onReview={onReview} />
        if (operation?.status === 'failed') return <div className="flex flex-col items-start gap-1">
          <PushStatus tone="failed">未完成</PushStatus>
          {operation.errorMessage && <span className="text-[12px] leading-[18px] text-[var(--srf-text-secondary)]">{operation.errorMessage}</span>}
        </div>
        if (operation?.status === 'success') return <PushStatus tone="done">已完成</PushStatus>
        if (operation?.status === 'skipped') return <PushStatus tone="neutral">未推送</PushStatus>
        return <PushStatus tone="neutral">待确认</PushStatus>
      },
    },
    {
      title: '禅道用例',
      key: 'remote',
      width: '18%',
      render: (_, item) => <span className="font-mono text-[12px] text-[var(--srf-text-secondary)]">{item.operation?.remoteCaseId ? `#${item.operation.remoteCaseId}` : '—'}</span>,
    },
  ]
}
