import { create } from 'zustand'
import type { Project } from '@/services/api'

export type ProjectPanelKind = 'members' | 'settings'
export type ProjectPanelState = { kind: ProjectPanelKind; projectId: string }

type WorkbenchState = {
  activeProjectId?: string
  projectModalOpen: boolean
  editingProject: Project | null
  projectPanel: ProjectPanelState | null
  setActiveProjectId: (projectId?: string) => void
  openProjectModal: (project?: Project) => void
  closeProjectModal: () => void
  openProjectPanel: (kind: ProjectPanelKind, projectId: string) => void
  closeProjectPanel: () => void
}

export const useWorkbenchStore = create<WorkbenchState>((set) => ({
  activeProjectId: undefined,
  projectModalOpen: false,
  editingProject: null,
  projectPanel: null,
  setActiveProjectId: (projectId) => set({ activeProjectId: projectId }),
  openProjectModal: (project) => set({ projectModalOpen: true, editingProject: project ?? null }),
  closeProjectModal: () => set({ projectModalOpen: false, editingProject: null }),
  openProjectPanel: (kind, projectId) => set({ projectPanel: { kind, projectId } }),
  closeProjectPanel: () => set({ projectPanel: null }),
}))
