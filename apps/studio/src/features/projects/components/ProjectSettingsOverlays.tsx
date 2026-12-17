import { LinkOutlined } from '@ant-design/icons'
import { Alert, Card, Divider, Drawer, Form, Input, Space, Typography, type FormInstance } from 'antd'
import type { ReactNode } from 'react'
import { ProjectActionButton } from '@/domain/projects/components/ProjectActionButton'
import { ProjectActionModal } from '@/domain/projects/components/ProjectActionModal'
import type { Project } from '@/domain/projects/types'
import { AppIcon } from '@/shared/icons'
import { getErrorMessage } from '@/utils/format'
import { ProjectMembersModal } from './ProjectMembersModal'

const { Text, Title } = Typography

export function ProjectSettingsOverlays({
  activeProject,
  activeProjectId,
  canManage,
  membersOpen,
  settingsOpen,
  projectModalOpen,
  editingProject,
  projectForm,
  savingProject,
  saveProjectError,
  deleteProjectId,
  deleteProjectName,
  deletingProject,
  zentaoSummary,
  zentaoModal,
  onCloseProjectPanel,
  onOpenProjectModal,
  onCloseProjectModal,
  onSaveProject,
  onRequestDeleteProject,
  onCancelDeleteProject,
  onConfirmDeleteProject,
  onOpenZentaoBinding,
}: {
  activeProject?: Project
  activeProjectId?: string
  canManage: boolean
  membersOpen: boolean
  settingsOpen: boolean
  projectModalOpen: boolean
  editingProject: Project | null
  projectForm: FormInstance
  savingProject: boolean
  saveProjectError: unknown
  deleteProjectId: string | null
  deleteProjectName?: string
  deletingProject: boolean
  zentaoSummary?: ReactNode
  zentaoModal?: ReactNode
  onCloseProjectPanel: () => void
  onOpenProjectModal: (project?: Project) => void
  onCloseProjectModal: () => void
  onSaveProject: (values: Pick<Project, 'name' | 'description'>) => void
  onRequestDeleteProject: (projectId: string) => void
  onCancelDeleteProject: () => void
  onConfirmDeleteProject: (projectId: string) => void
  onOpenZentaoBinding: () => void
}) {
  return (
    <>
      <Drawer
        title="项目设置"
        className="project-settings-drawer"
        size={480}
        styles={{ body: { padding: 24 } }}
        open={Boolean(settingsOpen && activeProject && canManage)}
        onClose={onCloseProjectPanel}
      >
        {activeProject && settingsOpen && canManage ? (
          <>
            <Title level={5}>基本信息</Title>
            <Card size="small">
              <div className="project-settings-row flex items-center justify-between gap-4">
                <div className="project-settings-copy min-w-0 [overflow-wrap:anywhere]">
                  <Text type="secondary">项目名称</Text>
                  <div><Text strong>{activeProject.name}</Text></div>
                </div>
                <ProjectActionButton action="manage" projectId={activeProjectId} operation="edit" className="shrink-0" onClick={() => { onCloseProjectPanel(); onOpenProjectModal(activeProject) }}>
                  编辑
                </ProjectActionButton>
              </div>
              <div className="mt-3"><Text type="secondary">{activeProject.description || '暂无描述'}</Text></div>
            </Card>
            <Title level={5} className="mt-6">外部绑定</Title>
            <Card size="small">
              <div className="project-settings-row flex items-center justify-between gap-4">
                <Space size={10}><AppIcon name="zentao" size={32} /><Text strong>禅道</Text></Space>
                <ProjectActionButton action="manage" projectId={activeProjectId} icon={<LinkOutlined />} className="shrink-0" onClick={() => { onCloseProjectPanel(); onOpenZentaoBinding() }}>
                  配置
                </ProjectActionButton>
              </div>
              {zentaoSummary}
            </Card>
            <Divider className="mt-8 mb-5" />
            <div className="project-settings-row flex items-center justify-between gap-4">
              <Text type="secondary">项目操作</Text>
              <ProjectActionButton action="manage" projectId={activeProjectId} danger operation="delete" className="shrink-0" onClick={() => { onCloseProjectPanel(); if (activeProjectId) onRequestDeleteProject(activeProjectId) }}>
                删除项目
              </ProjectActionButton>
            </div>
          </>
        ) : null}
      </Drawer>

      <ProjectActionModal
        action="manage"
        projectId={deleteProjectId ?? undefined}
        title={`确认删除项目「${deleteProjectName || deleteProjectId}」？`}
        open={Boolean(deleteProjectId)}
        okText="删除项目"
        cancelText="取消"
        okButtonProps={{ danger: true }}
        confirmLoading={deletingProject}
        onCancel={onCancelDeleteProject}
        onOk={() => { if (deleteProjectId) onConfirmDeleteProject(deleteProjectId) }}
      >
        <Text>项目编号为 {deleteProjectId}，删除后无法恢复。</Text>
      </ProjectActionModal>

      {membersOpen && activeProjectId ? <ProjectMembersModal key={activeProjectId} projectId={activeProjectId} onClose={onCloseProjectPanel} /> : null}

      <ProjectActionModal
        action={editingProject ? 'manage' : undefined}
        projectId={editingProject?.projectId}
        title={editingProject ? '编辑项目' : '新建项目'}
        open={projectModalOpen}
        onCancel={onCloseProjectModal}
        onOk={() => projectForm.submit()}
        confirmLoading={savingProject}
      >
        {saveProjectError ? <Alert showIcon type="error" title={getErrorMessage(saveProjectError)} /> : null}
        <Form form={projectForm} layout="vertical" onFinish={onSaveProject} requiredMark={false}>
          <Form.Item name="name" label="项目名称" rules={[{ required: true, message: '请输入项目名称' }]}>
            <Input maxLength={64} />
          </Form.Item>
          <Form.Item name="description" label="项目描述">
            <Input.TextArea maxLength={256} rows={4} />
          </Form.Item>
        </Form>
      </ProjectActionModal>

      {zentaoModal}
    </>
  )
}
