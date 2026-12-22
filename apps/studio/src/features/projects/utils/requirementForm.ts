import type { RequirementListItem } from '@/features/requirements/types'
import type { RequirementFormValues } from '@/domain/requirements/editor'
import { normalizeRequirementDocumentType } from '@/domain/requirements/requirementDocument'

export function buildRequirementFormDefaults(requirement: RequirementListItem | undefined, defaultSprintId: string | undefined): RequirementFormValues {
  const documentType = normalizeRequirementDocumentType(requirement?.documentType) ?? 'richtext'
  if (requirement) {
    return {
      sprintId: requirement.sprintId ?? '', name: requirement.name, documentType, documentContent: '', file: undefined,
      documentFileName: requirement.documentFilename, documentFilename: requirement.documentFilename, documentDownloadUrl: requirement.documentDownloadUrl,
    }
  }
  return {
    sprintId: defaultSprintId, name: '', documentType: 'richtext', documentContent: '', file: undefined,
    documentFileName: undefined, documentFilename: undefined, documentDownloadUrl: undefined,
  }
}
