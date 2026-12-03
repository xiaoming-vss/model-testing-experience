import { Radio, Select } from 'antd'
import { cx } from '@/shared/utils/cx'
import type { CasePushFlowState } from '../hooks/useCasePushWorkflow'
import type { CasePushPreviewItem } from '../types'
import { hasSameNameCandidates, unresolved } from '../utils/casePushModel'
import { PendingPushReview, PushStatus } from './casePushUi'

const choiceClass = 'm-0 rounded-[var(--srf-radius-control)] border border-[var(--srf-card-border)] px-2 py-1 has-checked:border-[var(--srf-accent-border)] has-checked:bg-[var(--srf-accent-soft)]'

function CandidateChoice({ item, choice, disabled, onChange }: {
  item: CasePushPreviewItem
  choice: number | undefined
  disabled: boolean
  onChange: (choice: number) => void
}) {
  const single = item.candidates.length === 1 ? item.candidates[0] : undefined
  return <div className="flex min-w-0 flex-wrap items-center gap-2">
    <Radio.Group
      name={`case-push-${item.caseId}`}
      aria-label={`推送方式：${item.title}`}
      value={choice}
      disabled={disabled}
      onChange={event => onChange(event.target.value)}
      className="flex flex-wrap gap-x-2 gap-y-1"
    >
      <Radio className={choiceClass} value={0}>新建用例</Radio>
      {single && <Radio className={choiceClass} value={single.id} title={single.title}>绑定 #{single.id}</Radio>}
    </Radio.Group>
    {!single && <Select
      aria-label={`绑定禅道用例：${item.title}`}
      className="w-44 max-w-full flex-auto"
      placeholder="选择要绑定的用例"
      value={choice === 0 ? undefined : choice}
      disabled={disabled}
      onChange={onChange}
      optionLabelProp="label"
      options={item.candidates.map(remote => ({ value: remote.id, label: `绑定 #${remote.id}`, title: remote.title }))}
      optionRender={option => <span>{option.label} · {option.data.title}</span>}
    />}
  </div>
}

export function CasePushPreviewRow({ item, flow }: { item: CasePushPreviewItem; flow: CasePushFlowState }) {
  const choice = flow.choices[item.caseId]
  const candidate = hasSameNameCandidates(item)
  const blocked = unresolved(item.operation)
  const awaitingChoice = candidate && !blocked && choice === undefined

  return <li className="grid grid-cols-[minmax(0,1fr)_minmax(0,auto)] items-center gap-x-4 gap-y-2 px-3 py-2.5 max-narrow-sm:grid-cols-1">
    <div className="min-w-0">
      <p className="m-0 text-[13px] font-semibold [overflow-wrap:anywhere] text-[var(--srf-text)]">{item.title}</p>
      <p className={cx('mt-0.5 mb-0 text-xs', awaitingChoice ? 'tone-amber text-[var(--srf-tone-text)]' : 'text-[var(--srf-text-secondary)]')}>
        <span title={item.caseId}>{item.caseId.slice(0, 8)}</span>
        {candidate && ' · 禅道有同名候选'}
      </p>
      {item.mappedRemoteDeleted && <p className="mt-0.5 mb-0 text-xs text-[var(--srf-text-secondary)]">原绑定用例已在禅道删除，请核对推送方式</p>}
    </div>
    {blocked
      ? <PendingPushReview item={item} busy={flow.busy} onReview={flow.actions.openReview} />
      : candidate
        ? <CandidateChoice
            item={item}
            choice={choice}
            disabled={flow.busy || flow.attempted}
            onChange={value => flow.setChoices(choices => ({ ...choices, [item.caseId]: value }))}
          />
        : item.mappedRemoteCaseId
          ? <PushStatus tone="update">将更新 #{item.mappedRemoteCaseId}</PushStatus>
          : <PushStatus tone="new">将新建用例</PushStatus>}
  </li>
}
