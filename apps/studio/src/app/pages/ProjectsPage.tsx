import { RequirementCodeBindingModal } from '@/features/base-services/components/RequirementCodeBindingModal'
import { ProjectsPage as ProjectsWorkspace } from '@/features/projects/pages/ProjectsPage'
import { RequirementDrawer } from '@/features/requirements/components/RequirementDrawer'

export function ProjectsPage() {
  return <ProjectsWorkspace RequirementDrawer={RequirementDrawer} RequirementCodeBindingModal={RequirementCodeBindingModal} />
}
