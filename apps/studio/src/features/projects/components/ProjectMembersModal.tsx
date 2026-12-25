import { CloseOutlined, SearchOutlined } from '@ant-design/icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, Button, Input, Modal, Popconfirm, Spin, Tooltip } from 'antd'
import { useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useAuthStore } from '@/domain/auth/store/auth.store'
import { projectsApi } from '@/domain/projects/api/projects.api'
import { useProjectAccess } from '@/domain/projects/hooks/useProjectAccess'
import { useWorkbenchStore } from '@/domain/projects/store/workbench.store'
import type { ProjectMember } from '@/domain/projects/types'
import { listItems } from '@/shared/api/request'
import { getErrorMessage } from '@/utils/format'
import { ProjectMemberPicker } from './ProjectMemberPicker'
import { ProjectMemberRow, type MemberRowConfirm } from './ProjectMemberRow'
import {
  PROJECT_ROLE_META,
  ROLE_FILTER_ITEMS,
  type AssignableProjectRole,
  type MemberRoleFilter,
} from './projectMemberRoles'
import styles from '../styles/project-members-modal.module.css'

function ProjectMemberRoleRail({
  projectName,
  counts,
  roleFilter,
  onSelect,
}: {
  projectName: string
  counts: Record<MemberRoleFilter, number>
  roleFilter: MemberRoleFilter
  onSelect: (next: MemberRoleFilter) => void
}) {
  return (
    <aside className={styles.rail}>
      <div className={styles.railHeader}>
        <div className={styles.railTitle}>{`项目成员 · ${projectName}`}</div>
        <div className={styles.railMeta}>{`共 ${counts.all} 人`}</div>
      </div>

      <nav className={styles.railNav} aria-label="按角色筛选">
        {ROLE_FILTER_ITEMS.map(item => (
          <button
            key={item.key}
            type="button"
            className={`${styles.railItem} ${roleFilter === item.key ? styles.railItemActive : ''}`}
            onClick={() => onSelect(item.key)}
          >
            <span>{item.label}</span>
            <span className={styles.railCount}>{counts[item.key]}</span>
          </button>
        ))}
      </nav>

      <div className={styles.capCard}>
        {roleFilter === 'all' ? (
          <>
            <div className={styles.capTitle}>角色权限速览</div>
            <div className={styles.capHint}>点击上方具体角色，可实时核对该角色的读写与访问边界。</div>
          </>
        ) : (
          <>
            <div className={styles.capTitle}>{`${PROJECT_ROLE_META[roleFilter].short}权限范围`}</div>
            <ul className={styles.capList}>
              {PROJECT_ROLE_META[roleFilter].caps.map(([label, allowed]) => (
                <li key={label} className={styles.capListItem}>
                  <span className={allowed ? styles.capYes : styles.capNo}>{allowed ? '✓' : '✕'}</span>
                  <span className={allowed ? undefined : styles.capTextDisabled}>{label}</span>
                </li>
              ))}
            </ul>
          </>
        )}
      </div>
    </aside>
  )
}

function ProjectMembersHeader({
  title,
  count,
  filterOpen,
  filterKeyword,
  onFilterOpenChange,
  onFilterKeywordChange,
  onClose,
}: {
  title: string
  count: number
  filterOpen: boolean
  filterKeyword: string
  onFilterOpenChange: (open: boolean) => void
  onFilterKeywordChange: (value: string) => void
  onClose: () => void
}) {
  return (
    <header className={styles.mainHeader}>
      <div className="flex min-w-0 flex-1 items-center gap-2">
        <h3 className={styles.mainTitle}>{title}</h3>
        <span className={styles.mainCount}>{`${count} 人`}</span>
      </div>
      <div className="flex shrink-0 items-center gap-1.5">
        {filterOpen ? (
          <Input
            size="small"
            className="w-44"
            autoFocus
            allowClear
            aria-label="筛选已有成员"
            placeholder="筛选已有成员…"
            prefix={<SearchOutlined />}
            value={filterKeyword}
            onChange={(event) => onFilterKeywordChange(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Escape') {
                onFilterOpenChange(false)
                onFilterKeywordChange('')
              }
            }}
          />
        ) : (
          <Tooltip title="筛选已有成员">
            <Button
              type="text"
              size="small"
              aria-label="筛选已有成员"
              icon={<SearchOutlined />}
              onClick={() => onFilterOpenChange(true)}
            />
          </Tooltip>
        )}
        <Button type="text" size="small" aria-label="Close" icon={<CloseOutlined />} onClick={onClose} />
      </div>
    </header>
  )
}

export function ProjectMembersModal({ projectId, onClose }: { projectId: string; onClose: () => void }) {
  const { project, can } = useProjectAccess(projectId)
  const currentUserId = useAuthStore(state => state.user?.userId)
  const client = useQueryClient()
  const navigate = useNavigate()
  const [roleFilter, setRoleFilter] = useState<MemberRoleFilter>('all')
  const [filterOpen, setFilterOpen] = useState(false)
  const [filterKeyword, setFilterKeyword] = useState('')
  const [rowConfirm, setRowConfirm] = useState<MemberRowConfirm>(null)

  const membersQuery = useQuery({
    queryKey: ['projectMembers', projectId],
    queryFn: () => projectsApi.getProjectMembers(projectId),
  })

  const mutation = useMutation({
    mutationFn: async (operation: () => Promise<unknown>) => operation(),
    onSuccess: async () => {
      setRowConfirm(null)
      // Ownership transfer can revoke management access before permissions refresh.
      await client.invalidateQueries({ predicate: query => query.queryKey[0] !== 'projectMemberCandidates' })
    },
  })

  const leave = useMutation({
    mutationFn: () => projectsApi.leaveProject(projectId),
    onSuccess: async () => {
      onClose()
      const workbench = useWorkbenchStore.getState()
      if (workbench.activeProjectId !== projectId) {
        client.removeQueries({ predicate: query => query.queryKey.includes(projectId) })
        await client.invalidateQueries({ queryKey: ['projects'] })
        return
      }
      await client.cancelQueries()
      client.removeQueries()
      workbench.setActiveProjectId(undefined)
      navigate('/projects')
    },
  })

  const allMembers = useMemo<ProjectMember[]>(() => listItems(membersQuery.data), [membersQuery.data])
  const counts = useMemo(() => {
    const next: Record<MemberRoleFilter, number> = { all: allMembers.length, owner: 0, member: 0, viewer: 0, developer: 0 }
    allMembers.forEach(member => { next[member.role] += 1 })
    return next
  }, [allMembers])

  const visibleMembers = useMemo(() => {
    const term = filterKeyword.trim().toLowerCase()
    return allMembers
      .filter(member => roleFilter === 'all' || member.role === roleFilter)
      .filter(member => !term || [member.name, member.email].some(value => value?.toLowerCase().includes(term)))
  }, [allMembers, roleFilter, filterKeyword])

  const canManage = can('manage')
  const error = membersQuery.error || mutation.error || leave.error
  const activeTitle = roleFilter === 'all' ? '全部成员' : PROJECT_ROLE_META[roleFilter].label
  const lockedRole: AssignableProjectRole | undefined = roleFilter === 'all' || roleFilter === 'owner' ? undefined : roleFilter

  return (
    <Modal
      mask={{ closable: false }}
      centered
      open
      onCancel={onClose}
      width={1160}
      footer={null}
      closable={false}
      rootClassName={styles.modalRoot}
      styles={{ body: { padding: 0 } }}
    >
      <div className={`tp-surface ${styles.modalShell}`}>
        <ProjectMemberRoleRail
          projectName={project?.name ?? ''}
          counts={counts}
          roleFilter={roleFilter}
          onSelect={(next) => { setRoleFilter(next); setRowConfirm(null) }}
        />

        <div className={styles.main}>
          <ProjectMembersHeader
            title={activeTitle}
            count={visibleMembers.length}
            filterOpen={filterOpen}
            filterKeyword={filterKeyword}
            onFilterOpenChange={setFilterOpen}
            onFilterKeywordChange={setFilterKeyword}
            onClose={onClose}
          />

          {error ? <div className="px-[18px] pt-3"><Alert type="error" showIcon title={getErrorMessage(error)} /></div> : null}

          {canManage && roleFilter !== 'owner' ? (
            <div className={styles.addBar}>
              <ProjectMemberPicker
                key={projectId}
                projectId={projectId}
                enabled={canManage}
                members={allMembers}
                lockedRole={lockedRole}
              />
            </div>
          ) : null}

          <div className={styles.listScroll}>
            {membersQuery.isLoading ? (
              <div className="grid min-h-48 place-items-center"><Spin /></div>
            ) : visibleMembers.length ? (
              visibleMembers.map(member => (
                <ProjectMemberRow
                  key={member.userId}
                  member={member}
                  isCurrentUser={Boolean(currentUserId && member.userId === currentUserId)}
                  canManage={canManage}
                  busy={mutation.isPending}
                  confirm={rowConfirm}
                  onConfirmChange={setRowConfirm}
                  onRoleChange={(userId, role) => mutation.mutate(() => projectsApi.updateProjectMember(projectId, userId, role))}
                  onTransfer={(userId) => mutation.mutate(() => projectsApi.transferProjectOwnership(projectId, userId))}
                  onRemove={(userId) => mutation.mutate(() => projectsApi.removeProjectMember(projectId, userId), {
                    onSuccess: () => client.invalidateQueries({ queryKey: ['projectMemberCandidates', projectId] }),
                  })}
                />
              ))
            ) : (
              <div className="grid min-h-40 place-items-center text-xs opacity-65">
                {filterKeyword.trim() ? '未找到匹配的成员' : '该分组下暂无成员'}
              </div>
            )}
          </div>

          <footer className={styles.footer}>
            <span>
              {roleFilter === 'owner'
                ? '项目始终保留 1 位所有者，可通过成员行「···」移交'
                : canManage
                  ? '支持多选批量添加成员，点击成员行末「···」可移交所有权或移出'
                  : '仅项目所有者可添加成员或调整角色'}
            </span>
            {project?.role && project.role !== 'owner' ? (
              <Popconfirm
                title="退出此项目？"
                description="你将无法访问项目资产，未完成任务会失败。"
                onConfirm={() => leave.mutate()}
              >
                <Button danger size="small" loading={leave.isPending} disabled={mutation.isPending}>退出项目</Button>
              </Popconfirm>
            ) : null}
          </footer>
        </div>
      </div>
    </Modal>
  )
}
