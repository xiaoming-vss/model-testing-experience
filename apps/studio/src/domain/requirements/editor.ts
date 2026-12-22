import type { FormInstance } from 'antd'
import type { RequirementCreatePayload } from '@/services/api'

export type RequirementFormValues = RequirementCreatePayload & {
  sprintId?: string
  documentFileName?: string
  documentFilename?: string
  documentDownloadUrl?: string
}

export type RequirementDrawerProps = {
  title: string
  open: boolean
  form: FormInstance
  loading: boolean
  error: unknown
  documentLoading?: boolean
  documentError?: string
  projectId?: string
  onClose: () => void
  onDocumentTypeChange?: () => void
  mode?: 'create' | 'edit'
  sprintOptions?: Array<{ label: string; value: string }>
  onFinish: (values: RequirementFormValues) => void
}

export type RequirementCodeBindingModalProps = {
  open: boolean
  onClose: () => void
  projectId: string
  requirementId: string
  requirementName?: string
}
