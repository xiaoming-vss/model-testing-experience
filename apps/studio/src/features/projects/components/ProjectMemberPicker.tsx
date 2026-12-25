import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, Select, Tag, Typography } from 'antd'
import { useEffect, useState } from 'react'
import { projectsApi } from '@/domain/projects/api/projects.api'
import { ProjectActionButton } from '@/domain/projects/components/ProjectActionButton'
import type { ProjectMemberCandidate } from '@/domain/projects/types'
import { api } from '@/services/api'
import { listItems } from '@/shared/api/request'
import { message } from '@/shared/utils/feedback'
import { getErrorMessage } from '@/utils/format'
import { ASSIGNABLE_ROLE_OPTIONS, PROJECT_ROLE_META, type AssignableProjectRole } from './projectMemberRoles'

export function MemberIdentity({ user }: { user: ProjectMemberCandidate }) {
  return <div className="min-w-0 whitespace-normal break-all">
    <div className="text-[13px] font-medium leading-snug">{user.name}</div>
    {user.email?.trim() && <Typography.Text type="secondary" className="block truncate text-xs">{user.email}</Typography.Text>}
  </div>
}

type Props = {
  projectId: string
  enabled: boolean
  members: ProjectMemberCandidate[]
  lockedRole?: AssignableProjectRole
}

function option(user: ProjectMemberCandidate, disabled: boolean) {
  return { value: user.userId, label: user.name, user, disabled }
}

export function ProjectMemberPicker({ projectId, enabled, members, lockedRole }: Props) {
  const client = useQueryClient()
  const [selected, setSelected] = useState<{ value: string; label: string }[]>([])
  const [role, setRole] = useState<AssignableProjectRole>('member')
  const [search, setSearch] = useState('')
  const [keyword, setKeyword] = useState('')

  useEffect(() => {
    const timer = setTimeout(() => setKeyword(search.trim()), 225)
    return () => clearTimeout(timer)
  }, [search])

  const effectiveRole = lockedRole ?? role
  const config = useQuery({ queryKey: ['authConfig'], queryFn: api.getAuthConfig, enabled, retry: false })
  const candidates = useQuery({
    queryKey: ['projectMemberCandidates', projectId, keyword],
    queryFn: () => projectsApi.getProjectMemberCandidates(projectId, { search: keyword }),
    enabled,
  })
  const add = useMutation({
    mutationFn: () => projectsApi.addProjectMembers(projectId, { userIds: selected.map(user => user.value), role: effectiveRole }),
    onSuccess: async () => {
      setSelected([])
      setSearch('')
      setKeyword('')
      message.success('已添加项目成员')
      await Promise.all(['projectMembers', 'projectMemberCandidates'].map(key =>
        client.invalidateQueries({ queryKey: [key, projectId] })))
    },
  })

  const term = search.trim().toLowerCase()
  const existing = term ? members.filter(user =>
    [user.name, user.email].some(value => value?.toLowerCase().includes(term))) : []
  const waiting = keyword !== search.trim() || candidates.isLoading
  const available = waiting || !enabled ? [] : listItems(candidates.data)
  const options = [...available.map(user => option(user, false)), ...existing.map(user => option(user, true))]
  const disabled = !enabled || add.isPending
  const empty = config.data?.ldapEnabled
    ? '未找到已登录平台的活跃用户；若为 AD/LDAP 账号，请先让对方登录一次平台'
    : '未找到匹配的活跃用户，请确认对方已注册账号'
  const error = add.error || candidates.error
  const placeholder = lockedRole
    ? `输入用户名或邮箱，添加为「${PROJECT_ROLE_META[lockedRole].short}」…`
    : '输入用户名或邮箱添加新成员…'

  return <div className="space-y-2">
    {error && <Alert type="error" showIcon title={getErrorMessage(error)} />}
    <div className="flex w-full flex-wrap items-center gap-2">
      <Select
        className="min-w-44 flex-1"
        size="middle"
        mode="multiple"
        aria-label="搜索成员"
        placeholder={placeholder}
        showSearch={{ searchValue: search, onSearch: setSearch, filterOption: false }}
        labelInValue
        value={selected}
        onChange={setSelected}
        disabled={disabled}
        maxCount={50}
        maxTagCount={3}
        loading={waiting}
        notFoundContent={waiting ? '搜索中…' : candidates.error ? '搜索失败' : empty}
        options={options}
        virtual={false}
        optionRender={({ data }) => (
          <div className="grid grid-cols-[1fr_auto] items-center gap-2">
            <MemberIdentity user={data.user} />
            {data.disabled && <Tag>已在项目中</Tag>}
          </div>
        )}
      />
      {!lockedRole && (
        <Select
          className="w-34"
          aria-label="新成员角色"
          value={role}
          onChange={setRole}
          disabled={disabled}
          popupMatchSelectWidth={256}
          options={ASSIGNABLE_ROLE_OPTIONS}
          optionRender={({ data }) => (
            <div className="whitespace-normal py-0.5">
              <div className="text-[13px] font-medium">{data.label}</div>
              <div className="text-[11px] opacity-70">{data.desc}</div>
            </div>
          )}
        />
      )}
      <ProjectActionButton
        action="manage"
        projectId={projectId}
        type="primary"
        disabled={disabled || !selected.length}
        loading={add.isPending}
        onClick={() => add.mutate()}
      >
        {selected.length > 1 ? `添加成员 (${selected.length})` : '添加成员'}
      </ProjectActionButton>
    </div>
  </div>
}
