export type RequirementDocumentType = 'word' | 'docx' | 'richtext'

export type RequirementMetadata = {
  requirementId?: string
  sprintId?: string
  name: string
  documentType?: RequirementDocumentType
  documentFilename?: string
  documentHash?: string
  documentFileId?: string
  documentDownloadUrl?: string
  createdAt?: string
  updatedAt?: string
}

export type Requirement = RequirementMetadata & { documentContent?: string }

export type RequirementListItem = RequirementMetadata & {
  sprintName: string
  codeBindings?: { repository: string; branch: string; baselineBranch?: string }[]
}

export type { RequirementOption } from '@/domain/requirements/types'

export type RequirementCreatePayload = {
  name: string
  documentType: RequirementDocumentType
  documentContent?: string
  file?: File
  onUploadProgress?: (percent: number) => void
}

export type RequirementUpdatePayload = Partial<
  Pick<Requirement, 'name' | 'documentType' | 'documentContent' | 'documentFileId'>
>

export type RequirementDocumentUploadPayload = {
  name?: string
  documentType?: RequirementDocumentType
  documentContent?: string
  file?: File
  onUploadProgress?: (percent: number) => void
}
