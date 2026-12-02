import { LinkOutlined } from '@ant-design/icons'
import { Button, Select } from 'antd'
import type { TableProps } from 'antd'
import type { CasePushPreviewItem } from '../types'
import { actionOf, unresolved } from '../utils/casePushModel'
import { CaseTitle, StatusChip } from './casePushUi'

export function previewColumns({ choices, busy, attempted, onChoice, onReview }: {
  choices: Record<string, number>
  busy: boolean
  attempted: boolean
  onChoice: (caseId: string, value: number) => void
  onReview: (item: CasePushPreviewItem) => void
}): TableProps<CasePushPreviewItem>['columns'] {
  return [
    { title: '用例', key: 'title', width: '50%', ellipsis: true, render: (_, item) => <CaseTitle item={item} /> },
    {
      title: '推送方式', key: 'choice', width: '34%', render: (_, item) => item.mappedRemoteCaseId
        ? <span className="tone-green inline-flex items-center gap-1 text-[12px] text-[var(--srf-tone-text)]"><LinkOutlined />更新已绑定用例 #{item.mappedRemoteCaseId}</span>
        : <Select
          aria-label={`推送方式：${item.title}`}
          className="w-full"
          placeholder="请选择绑定已有用例或新建"
          value={choices[item.caseId]}
          disabled={busy || attempted || unresolved(item.operation)}
          onChange={value => onChoice(item.caseId, value)}
          options={[
            { value: 0, label: '新建独立用例' },
            ...item.candidates.map(candidate => ({ value: candidate.id, label: `绑定 #${candidate.id} · ${candidate.title}` })),
          ]}
        />,
    },
    {
      title: '动作', key: 'action', width: '16%', render: (_, item) => {
        if (unresolved(item.operation)) return <div className="flex flex-col items-start gap-1">
          <StatusChip tone="warning">待核对</StatusChip>
          {item.operation?.errorMessage && <span className="text-[11px] leading-[16px] text-[var(--srf-text-secondary)]">{item.operation.errorMessage}</span>}
          <Button size="small" disabled={busy} onClick={() => onReview(item)}>核对结果</Button>
        </div>
        const action = actionOf(item, choices)
        return <StatusChip tone={action.tone}>{action.label}</StatusChip>
      },
    },
  ]
}

export function resultColumns({ busy, onReview }: {
  busy: boolean
  onReview: (item: CasePushPreviewItem) => void
}): TableProps<CasePushPreviewItem>['columns'] {
  return [
    { title: '用例', key: 'title', width: '52%', ellipsis: true, render: (_, item) => <CaseTitle item={item} /> },
    {
      title: '结果', key: 'result', width: '34%', render: (_, item) => {
        const operation = item.operation
        if (unresolved(operation)) return <div className="flex flex-col items-start gap-1">
          <StatusChip tone="warning">待核对</StatusChip>
          {operation?.errorMessage && <span className="text-[11px] leading-[16px] text-[var(--srf-text-secondary)]">{operation.errorMessage}</span>}
          <Button size="small" disabled={busy} onClick={() => onReview(item)}>核对结果</Button>
        </div>
        if (operation?.status === 'failed') return <div className="flex flex-col items-start gap-1">
          <StatusChip tone="failed">未完成</StatusChip>
          {operation.errorMessage && <span className="text-[11px] leading-[16px] text-[var(--srf-text-secondary)]">{operation.errorMessage}</span>}
        </div>
        if (operation?.status === 'success') return <StatusChip tone="done">已完成</StatusChip>
        if (operation?.status === 'skipped') return <StatusChip tone="neutral">未推送</StatusChip>
        return <StatusChip tone="neutral">待确认</StatusChip>
      },
    },
    {
      title: '禅道用例', key: 'remote', width: '14%', render: (_, item) => <span className="font-mono text-[11px] text-[var(--srf-text-secondary)]">{item.operation?.remoteCaseId ? `#${item.operation.remoteCaseId}` : '—'}</span>,
    },
  ]
}
