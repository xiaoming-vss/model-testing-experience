import { LinkOutlined, PlusOutlined } from '@ant-design/icons'
import { Button, Select } from 'antd'
import type { TableProps } from 'antd'
import type { CasePushPreviewItem } from '../types'
import { actionOf, unresolved } from '../utils/casePushModel'
import { CaseTitle, PushStatus } from './casePushUi'

function deletedNote(item: CasePushPreviewItem) {
  if (!item.mappedRemoteDeleted) return null
  return <span className="text-[12px] leading-[18px] text-[var(--srf-text-secondary)]">原绑定用例已在禅道删除，请核对推送方式</span>
}

function choiceCell({ item, choice, busy, attempted, onChoice }: {
  item: CasePushPreviewItem
  choice: number | undefined
  busy: boolean
  attempted: boolean
  onChoice: (caseId: string, value: number) => void
}) {
  if (item.mappedRemoteCaseId) {
    return <span className="tone-green inline-flex items-center gap-1 text-[12px] text-[var(--srf-tone-text)]">
      <LinkOutlined />更新已绑定用例 #{item.mappedRemoteCaseId}
    </span>
  }
  if (!item.candidates.length) {
    return <div className="flex min-w-0 flex-col gap-1.5">
      {deletedNote(item)}
      <span className="inline-flex items-center gap-2 text-[13px] text-[var(--srf-text-secondary)]">
        <PlusOutlined className="text-[var(--srf-text-muted)]" />新建独立用例
      </span>
    </div>
  }
  return <div className="flex flex-col space-y-1">
    {deletedNote(item)}
    <Select
      aria-label={`推送方式：${item.title}`}
      className="w-full"
      placeholder="请选择绑定已有用例或新建"
      value={choice}
      disabled={busy || attempted || unresolved(item.operation)}
      onChange={value => onChoice(item.caseId, value)}
      options={[
        { value: 0, label: '新建独立用例' },
        ...item.candidates.map(candidate => ({ value: candidate.id, label: `绑定 #${candidate.id} · ${candidate.title}` })),
      ]}
    />
  </div>
}

function pendingReview(item: CasePushPreviewItem, busy: boolean, onReview: (item: CasePushPreviewItem) => void) {
  return <div className="flex flex-col items-start gap-1">
    <PushStatus tone="warning">待核对</PushStatus>
    {item.operation?.errorMessage && <span className="text-[12px] leading-[18px] text-[var(--srf-text-secondary)]">{item.operation.errorMessage}</span>}
    <Button size="small" disabled={busy} onClick={() => onReview(item)}>核对结果</Button>
  </div>
}

export function previewColumns({ choices, busy, attempted, onChoice, onReview }: {
  choices: Record<string, number>
  busy: boolean
  attempted: boolean
  onChoice: (caseId: string, value: number) => void
  onReview: (item: CasePushPreviewItem) => void
}): TableProps<CasePushPreviewItem>['columns'] {
  return [
    { title: '用例', key: 'title', width: '46%', ellipsis: true, render: (_, item) => <CaseTitle item={item} /> },
    {
      title: '推送方式',
      key: 'choice',
      width: '38%',
      render: (_, item) => choiceCell({ item, choice: choices[item.caseId], busy, attempted, onChoice }),
    },
    {
      title: '结果',
      key: 'action',
      width: '16%',
      render: (_, item) => unresolved(item.operation)
        ? pendingReview(item, busy, onReview)
        : <PushStatus tone={actionOf(item, choices).tone}>{actionOf(item, choices).label}</PushStatus>,
    },
  ]
}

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
        if (unresolved(operation)) return pendingReview(item, busy, onReview)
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
