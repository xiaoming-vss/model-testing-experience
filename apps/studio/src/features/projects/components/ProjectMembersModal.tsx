import { ProjectActionButton } from '@/domain/projects/components/ProjectActionButton'
import { Alert, Button, Modal, Popconfirm, Select, Space, Table, Tag, Tooltip } from 'antd'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { projectsApi } from '@/domain/projects/api/projects.api'
import { roleLabels, useProjectAccess } from '@/domain/projects/hooks/useProjectAccess'
import { useWorkbenchStore } from '@/domain/projects/store/workbench.store'
import { listItems } from '@/shared/api/request'
import { getErrorMessage } from '@/utils/format'
import type { ProjectMember } from '@/domain/projects/types'
import { MemberIdentity, ProjectMemberPicker } from './ProjectMemberPicker'

const roles = [{ value: 'member', label: '普通成员' }, { value: 'viewer', label: '只读成员' }, { value: 'developer', label: '开发（仅 Bug）' }]

export function ProjectMembersModal({ projectId, onClose }: { projectId: string; onClose: () => void }) {
  const { project, can } = useProjectAccess(projectId)
  const client = useQueryClient()
  const navigate = useNavigate()
  const members = useQuery({ queryKey: ['projectMembers', projectId], queryFn: () => projectsApi.getProjectMembers(projectId) })
  const mutation = useMutation({
    mutationFn: async (operation: () => Promise<unknown>) => operation(),
    onSuccess: async () => {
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
  const error = members.error || mutation.error || leave.error
  return <Modal mask={{ closable: false }} centered title={`项目成员 · ${project?.name ?? ''}`} open onCancel={onClose} width={700} footer={null}>
    {error ? <Alert type="error" showIcon title={getErrorMessage(error)} /> : null}
    <ProjectMemberPicker key={projectId} projectId={projectId} roles={roles} enabled={can('manage')} members={listItems(members.data)} />
    <Table<ProjectMember> rowKey="userId" dataSource={listItems(members.data)} loading={members.isLoading} pagination={false} columns={[
      { title: '成员', render: (_, member) => <MemberIdentity user={member} /> },
      { title: '角色', render: (_, member) => member.role !== 'owner'
        ? <Tooltip title={can('manage') ? undefined : '仅项目所有者可以操作'}><span><Select aria-label={`${member.name}的角色`} value={member.role} options={roles} disabled={!can('manage') || mutation.isPending} onChange={(role) => mutation.mutate(() => projectsApi.updateProjectMember(projectId, member.userId, role))} /></span></Tooltip>
        : <Tag>{roleLabels[member.role]}</Tag> },
      { title: '操作', render: (_, member) => member.role !== 'owner' ? <Space>
        <Popconfirm disabled={!can('manage')} title={`将所有权转移给 ${member.name}？`} description="你将成为普通成员，无法再管理项目和绑定。" onConfirm={() => mutation.mutate(() => projectsApi.transferProjectOwnership(projectId, member.userId))}>
          <ProjectActionButton action="manage" projectId={projectId} disabled={mutation.isPending}>转移所有权</ProjectActionButton>
        </Popconfirm>
        <Popconfirm disabled={!can('manage')} title={`移除 ${member.name}？`} description="成员将失去访问权限，其未完成任务会失败。" onConfirm={() => mutation.mutate(() => projectsApi.removeProjectMember(projectId, member.userId), {
          onSuccess: () => client.invalidateQueries({ queryKey: ['projectMemberCandidates', projectId] }),
        })}>
          <ProjectActionButton action="manage" projectId={projectId} danger disabled={mutation.isPending}>移除</ProjectActionButton>
        </Popconfirm>
      </Space> : null },
    ]} />
    {project?.role && project.role !== 'owner' ? <Popconfirm title="退出此项目？" description="你将无法访问项目资产，未完成任务会失败。" onConfirm={() => leave.mutate()}>
      <Button danger loading={leave.isPending} disabled={mutation.isPending} style={{ marginTop: 20 }}>退出项目</Button>
    </Popconfirm> : null}
  </Modal>
}
