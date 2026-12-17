import type { ReactNode } from 'react'
import {
  AuditOutlined,
  BookOutlined,
  CodeOutlined,
  InfoCircleOutlined,
  KeyOutlined,
  MessageOutlined,
  SafetyCertificateOutlined,
} from '@ant-design/icons'
import { cx } from '@/shared/utils/cx'
import type { AgentHubSection } from './agentHubMeta'
import {
  agentSidebarBodyClass,
  agentSidebarCardClass,
  agentSidebarCountActiveClass,
  agentSidebarCountClass,
  agentSidebarFootClass,
  agentSidebarGroupLabelClass,
  agentSidebarHeadClass,
  agentSidebarNavItemActiveClass,
  agentSidebarNavItemClass,
  agentSidebarNavLabelClass,
  agentSidebarNavListClass,
} from './agentHubClasses'

type NavItem = {
  key: AgentHubSection
  label: string
  icon: ReactNode
  badge?: string | number
}

type Props = {
  activeSection: AgentHubSection
  onSelect: (section: AgentHubSection) => void
  userName?: string
  enabled?: boolean
  activeGrantCount?: number
  busy?: boolean
}

export function AgentHubSidebar({
  activeSection,
  onSelect,
  userName,
  enabled,
  activeGrantCount,
  busy = false,
}: Props) {
  const groups: { title: string; items: NavItem[] }[] = [
    {
      title: '凭据与签发',
      items: [
        {
          key: 'grants',
          label: '本人授权',
          icon: <SafetyCertificateOutlined aria-hidden="true" />,
          badge: typeof activeGrantCount === 'number' ? activeGrantCount : undefined,
        },
        {
          key: 'device',
          label: '设备码审批',
          icon: <CodeOutlined aria-hidden="true" />,
        },
        {
          key: 'pat',
          label: '签发 PAT',
          icon: <KeyOutlined aria-hidden="true" />,
        },
      ],
    },
    {
      title: '日志与接入',
      items: [
        {
          key: 'audit',
          label: '审计记录',
          icon: <AuditOutlined aria-hidden="true" />,
        },
        {
          key: 'install',
          label: '安装指南',
          icon: <BookOutlined aria-hidden="true" />,
        },
        {
          key: 'usage',
          label: '如何使用 MTX',
          icon: <MessageOutlined aria-hidden="true" />,
        },
      ],
    },
  ]

  const statusText = enabled === false ? '试点未启用' : '试点已启用'
  const statusDotClass = enabled === false
    ? 'bg-[var(--srf-result-blocked)]'
    : 'bg-[var(--srf-result-passed)]'

  return (
    <aside aria-label="Agent 接入中心导航" className={agentSidebarCardClass}>
      <div className={agentSidebarHeadClass}>
        <div className="min-w-0">
          <h1 className="m-0 truncate text-[14px] font-semibold leading-5 text-[var(--srf-text)]">
            Agent 接入中心
          </h1>
          <div className="mt-0.5 flex items-center gap-1.5 text-[11.5px] leading-4 text-[var(--srf-text-secondary)]">
            <span className={cx('inline-block h-1.5 w-1.5 flex-none rounded-full', statusDotClass)} aria-hidden="true" />
            <span className="truncate">{userName ? `${userName} · ${statusText}` : statusText}</span>
          </div>
        </div>
      </div>

      <div
        role="tablist"
        aria-label="Agent 接入中心功能分组"
        aria-orientation="vertical"
        className={agentSidebarBodyClass}
      >
        {groups.map(group => (
          <div key={group.title} className="mb-2 last:mb-0">
            <p className={agentSidebarGroupLabelClass}>{group.title}</p>
            <div className={agentSidebarNavListClass}>
              {group.items.map(item => {
                const active = activeSection === item.key
                return (
                  <button
                    key={item.key}
                    type="button"
                    role="tab"
                    aria-selected={active}
                    disabled={busy}
                    className={cx(agentSidebarNavItemClass, active && agentSidebarNavItemActiveClass)}
                    onClick={() => onSelect(item.key)}
                  >
                    <span className={agentSidebarNavLabelClass}>
                      <span className="flex-none text-[14px]">{item.icon}</span>
                      <span className="truncate">{item.label}</span>
                    </span>
                    {item.badge !== undefined ? (
                      <span className={cx(agentSidebarCountClass, active && agentSidebarCountActiveClass)}>
                        {item.badge}
                      </span>
                    ) : null}
                  </button>
                )
              })}
            </div>
          </div>
        ))}
      </div>

      <div className={agentSidebarFootClass}>
        <InfoCircleOutlined className="mt-0.5 flex-none text-[var(--srf-accent)]" aria-hidden="true" />
        <span>只允许将获准的数据交给外部模型。私有部署无法限制本机模型的数据流向。</span>
      </div>
    </aside>
  )
}
