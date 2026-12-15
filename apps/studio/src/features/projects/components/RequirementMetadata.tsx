import { Tooltip, Typography } from 'antd'
import { AppIcon } from '@/shared/icons'
import type { RequirementListItem, RequirementMetadata } from '@/features/requirements/types'
import { formatTime } from '@/utils/format'

const { Text } = Typography

export function RequirementCodeSummary({ requirement }: { requirement: RequirementListItem }) {
  const bindings = requirement.codeBindings
  const label = (binding: { repository: string; branch: string; baselineBranch?: string }) =>
    `${binding.repository}${binding.branch ? ` · ${binding.branch}` : ''}${binding.baselineBranch ? ` → ${binding.baselineBranch}` : ''}`
  const count = bindings?.length ?? 0
  const bound = count > 0
  const labels = (bindings ?? []).map(label)
  return <Tooltip title={bound ? <>{labels.map((item, index) => <div key={index}>{item}</div>)}</> : undefined}>
    <span className={`requirements-binding-item inline-flex items-center gap-1 whitespace-nowrap text-[12px] font-medium leading-[18px] [&_img]:h-[14px] [&_img]:w-[14px] [&_img]:opacity-40 [&_img]:grayscale focus-visible:rounded-[4px] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--srf-accent)] ${bound ? 'is-bound text-[var(--srf-text)] [&_img]:opacity-100 [&_img]:grayscale-0' : 'text-[var(--srf-text-secondary)]'}`} tabIndex={bound ? 0 : undefined}>
      <AppIcon name="gitlab" size={14} />
      <span>软件仓库 {bound ? `已关联${count > 1 ? `（${count}）` : ''}` : '未关联'}</span>
    </span>
  </Tooltip>
}

export function RequirementCreatedTime({ requirement }: { requirement: RequirementMetadata }) {
  const time = formatTime(requirement.createdAt)
  return <Tooltip title={time}><Text>{time.replace(/:\d{2}$/, '')}</Text></Tooltip>
}

