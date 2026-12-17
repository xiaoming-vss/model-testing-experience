import { useEffect, useMemo, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Form } from 'antd'
import { hasProjectPermission } from '@/domain/projects/hooks/projectPermissions'
import { useWorkbenchStore } from '@/domain/projects/store/workbench.store'
import type { Project } from '@/domain/projects/types'
import { ZentaoBindingModal, ZentaoBindingSummary } from '@/features/base-services/components/ZentaoBindingPanel'
import { ProjectSettingsOverlays } from '@/features/projects/components/ProjectSettingsOverlays'
import { api } from '@/services/api'
import { message } from '@/shared/utils/feedback'
import { getErrorMessage, normalizeProjectId } from '@/utils/format'
import { buildProjectUpdatePayload } from '@/utils/updatePayload'

type AppProjectOverlaysProps = {
  projects: Project[]
  activeProjectId?: string
  activeCanRead: boolean
  activeCanManage: boolean
}

/**
 * 全局项目弹层（新建/编辑项目、项目成员、项目设置、禅道绑定、删除确认）。
 * 挂载在 AppShell 外壳层，避免在测试/Bug/资产库等页面操作项目时被迫跳回 /projects。
 */
export function AppProjectOverlays({
  projects,
  activeProjectId,
  activeCanRead,
  activeCanManage,
}: AppProjectOverlaysProps) {
  const queryClient = useQueryClient()
  const [projectForm] = Form.useForm()
  const [deleteProjectId, setDeleteProjectId] = useState<string | null>(null)
  const [zentaoProjectId, setZentaoProjectId] = useState<string | null>(null)

  const projectModalOpen = useWorkbenchStore((state) => state.projectModalOpen)
  const editingProject = useWorkbenchStore((state) => state.editingProject)
  const projectPanel = useWorkbenchStore((state) => state.projectPanel)
  const openProjectModal = useWorkbenchStore((state) => state.openProjectModal)
  const closeProjectModal = useWorkbenchStore((state) => state.closeProjectModal)
  const closeProjectPanel = useWorkbenchStore((state) => state.closeProjectPanel)
  const setActiveProjectId = useWorkbenchStore((state) => state.setActiveProjectId)

  const panelProjectId = projectPanel?.projectId
  const panelProject = useMemo(
    () => (panelProjectId ? projects.find((project) => normalizeProjectId(project) === panelProjectId) : undefined),
    [panelProjectId, projects],
  )
  const zentaoProject = useMemo(
    () => (zentaoProjectId ? projects.find((project) => normalizeProjectId(project) === zentaoProjectId) : undefined),
    [zentaoProjectId, projects],
  )

  const panelCanRead = panelProjectId
    ? (panelProjectId === activeProjectId ? activeCanRead : hasProjectPermission(panelProject, 'read'))
    : false
  const panelCanManage = panelProjectId
    ? (panelProjectId === activeProjectId ? activeCanManage : hasProjectPermission(panelProject, 'manage'))
    : false

  const membersOpen = Boolean(projectPanel?.kind === 'members' && panelProjectId && panelCanRead)
  const settingsOpen = Boolean(projectPanel?.kind === 'settings' && panelProjectId && panelProject && panelCanManage)

  useEffect(() => {
    if (projectModalOpen) {
      projectForm.setFieldsValue(editingProject ?? { name: '', description: '' })
    }
  }, [editingProject, projectForm, projectModalOpen])

  const saveProjectMutation = useMutation({
    mutationFn: (values: Pick<Project, 'name' | 'description'>) =>
      editingProject
        ? api.updateProject(normalizeProjectId(editingProject), buildProjectUpdatePayload(editingProject, values))
        : api.createProject(values),
    onSuccess: (project) => {
      message.success(editingProject ? '项目已更新' : '项目已创建')
      closeProjectModal()
      projectForm.resetFields()
      queryClient.invalidateQueries({ queryKey: ['projects'] })
      if (!editingProject && project) setActiveProjectId(normalizeProjectId(project))
    },
  })

  const deleteProjectMutation = useMutation({
    mutationFn: api.deleteProject,
    onSuccess: (_data, deletedId) => {
      message.success('项目已删除')
      if (deletedId === activeProjectId) setActiveProjectId(undefined)
      queryClient.invalidateQueries({ queryKey: ['projects'] })
    },
    onError: (error) => message.error(getErrorMessage(error)),
  })

  return (
    <ProjectSettingsOverlays
      activeProject={panelProject}
      activeProjectId={panelProjectId}
      canManage={panelCanManage}
      membersOpen={membersOpen}
      settingsOpen={settingsOpen}
      projectModalOpen={projectModalOpen}
      editingProject={editingProject}
      projectForm={projectForm}
      savingProject={saveProjectMutation.isPending}
      saveProjectError={saveProjectMutation.error}
      deleteProjectId={deleteProjectId}
      deleteProjectName={projects.find(project => normalizeProjectId(project) === deleteProjectId)?.name}
      deletingProject={deleteProjectMutation.isPending}
      zentaoSummary={settingsOpen && panelProjectId ? <ZentaoBindingSummary projectId={panelProjectId} /> : null}
      zentaoModal={zentaoProjectId ? (
        <ZentaoBindingModal
          open
          onClose={() => setZentaoProjectId(null)}
          projectId={zentaoProjectId}
          title={`绑定禅道项目 · ${zentaoProject?.name ?? ''}`}
        />
      ) : null}
      onCloseProjectPanel={closeProjectPanel}
      onOpenProjectModal={openProjectModal}
      onCloseProjectModal={closeProjectModal}
      onSaveProject={(values) => saveProjectMutation.mutate(values)}
      onRequestDeleteProject={setDeleteProjectId}
      onCancelDeleteProject={() => setDeleteProjectId(null)}
      onConfirmDeleteProject={(id) => deleteProjectMutation.mutate(id, { onSuccess: () => setDeleteProjectId(null) })}
      onOpenZentaoBinding={() => { if (panelProjectId) setZentaoProjectId(panelProjectId) }}
    />
  )
}
