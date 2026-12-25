import { CrownOutlined, MoreOutlined } from '@ant-design/icons'
import { Button, Dropdown, Select, Tooltip, Typography } from 'antd'
import type { ProjectMember } from '@/domain/projects/types'
import {
  ASSIGNABLE_ROLE_OPTIONS,
  PROJECT_ROLE_META,
  memberAvatarTone,
  memberInitials,
  type AssignableProjectRole,
} from './projectMemberRoles'
import styles from '../styles/project-members-modal.module.css'

export type MemberRowConfirm = { type: 'transfer' | 'remove'; userId: string } | null

interface Props {
  member: ProjectMember
  isCurrentUser: boolean
  canManage: boolean
  busy: boolean
  confirm: MemberRowConfirm
  onConfirmChange: (next: MemberRowConfirm) => void
  onRoleChange: (userId: string, role: AssignableProjectRole) => void
  onTransfer: (userId: string) => void
  onRemove: (userId: string) => void
}

export function ProjectMemberRow({
  member,
  isCurrentUser,
  canManage,
  busy,
  confirm,
  onConfirmChange,
  onRoleChange,
  onTransfer,
  onRemove,
}: Props) {
  const isConfirming = confirm?.userId === member.userId
  const roleMeta = PROJECT_ROLE_META[member.role]

  return (
    <div className={styles.memberRow}>
      <div className="flex min-w-0 flex-1 items-center gap-3">
        <span className={`${styles.avatar} ${memberAvatarTone(member.name)}`} aria-hidden="true">
          {memberInitials(member.name)}
        </span>
        <div className="min-w-0">
          <div className="flex items-center gap-1.5 text-[13px] font-medium leading-snug">
            <span className="truncate">{member.name}</span>
            {isCurrentUser && <span className={styles.meBadge}>我</span>}
          </div>
          {member.email?.trim() && (
            <Typography.Text type="secondary" className="block truncate text-xs">
              {member.email}
            </Typography.Text>
          )}
        </div>
      </div>

      <div className="flex shrink-0 items-center gap-1.5">
        {isConfirming ? (
          <div className={`${styles.confirmBox} ${confirm.type === 'remove' ? 'tone-red' : 'tone-amber'}`}>
            <span>{confirm.type === 'remove' ? '移除后失去访问权？' : '移交后你将变为普通成员？'}</span>
            <Button size="small" type="text" disabled={busy} onClick={() => onConfirmChange(null)}>
              取消
            </Button>
            {confirm.type === 'remove' ? (
              <Button size="small" type="primary" danger loading={busy} onClick={() => onRemove(member.userId)}>
                确认移除
              </Button>
            ) : (
              <Button size="small" type="primary" loading={busy} onClick={() => onTransfer(member.userId)}>
                确认转移
              </Button>
            )}
          </div>
        ) : member.role === 'owner' ? (
          <span className={`${styles.rolePill} ${roleMeta.toneClass}`}>
            <CrownOutlined />
            {roleMeta.label}
          </span>
        ) : (
          <>
            {canManage ? (
              <Select
                size="small"
                className="w-32"
                aria-label={`${member.name}的角色`}
                value={member.role}
                disabled={busy}
                popupMatchSelectWidth={256}
                options={ASSIGNABLE_ROLE_OPTIONS}
                onChange={(nextRole) => onRoleChange(member.userId, nextRole)}
                optionRender={({ data }) => (
                  <div className="whitespace-normal py-0.5">
                    <div className="text-[13px] font-medium">{data.label}</div>
                    <div className="text-[11px] opacity-70">{data.desc}</div>
                  </div>
                )}
              />
            ) : (
              <Tooltip title="仅项目所有者可以操作">
                <span className={`${styles.rolePill} ${roleMeta.toneClass}`}>{roleMeta.short}</span>
              </Tooltip>
            )}
            {canManage && (
              <Dropdown
                trigger={['click']}
                placement="bottomRight"
                disabled={busy}
                menu={{
                  items: [
                    { key: 'transfer', label: '转移项目所有权' },
                    { type: 'divider' },
                    { key: 'remove', label: '移出项目', danger: true },
                  ],
                  onClick: ({ key }) => {
                    if (key === 'transfer') onConfirmChange({ type: 'transfer', userId: member.userId })
                    if (key === 'remove') onConfirmChange({ type: 'remove', userId: member.userId })
                  },
                }}
              >
                <Button
                  type="text"
                  size="small"
                  aria-label={`${member.name}的更多操作`}
                  icon={<MoreOutlined />}
                  disabled={busy}
                />
              </Dropdown>
            )}
          </>
        )}
      </div>
    </div>
  )
}
