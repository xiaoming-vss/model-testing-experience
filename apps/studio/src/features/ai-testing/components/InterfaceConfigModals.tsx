import type { ConfigSaveSource } from '../hooks/useConfigWorkspace'
import type { addCommand, useRemovalFlow } from '../hooks/useInterfaceConfigAside'
import { RemovalConfirmModal } from './InterfaceConfigNotices'
import { InterfaceLibraryPickerModal } from './InterfaceLibraryPickerModal'

export type PickerSession = {
  sessionId: string
  requirementId: string
  viewKey: string
  candidateId?: string
  source?: ConfigSaveSource
  existingInterfaceIds: readonly string[]
}

export function WorkspaceModals({
  projectId, requirementId, listIds, pickerSession, pickerVersionChanged, uncertainAdd, busy, errorMessage,
  removal, onReplayAdd, onClosePicker, onAddInterfaces,
}: {
  projectId: string
  requirementId: string
  listIds: readonly string[]
  pickerSession?: PickerSession
  pickerVersionChanged: boolean
  uncertainAdd?: ReturnType<typeof addCommand>
  busy: boolean
  errorMessage?: string
  removal: ReturnType<typeof useRemovalFlow>
  onReplayAdd: () => Promise<void>
  onClosePicker: () => void
  onAddInterfaces: (interfaceIds: string[]) => Promise<boolean>
}) {
  return (
    <>
      <InterfaceLibraryPickerModal key={pickerSession?.sessionId ?? 'closed'} open={Boolean(pickerSession)}
        projectId={projectId} requirementId={requirementId}
        existingInterfaceIds={pickerSession?.existingInterfaceIds ?? listIds} saving={busy}
        versionChanged={pickerVersionChanged}
        uncertainAdd={Boolean(uncertainAdd && pickerSession && uncertainAdd.candidateId === pickerSession.candidateId)}
        errorMessage={pickerSession ? errorMessage : undefined}
        onReplayAdd={uncertainAdd ? onReplayAdd : undefined}
        onCancel={onClosePicker} onConfirm={onAddInterfaces} />
      <RemovalConfirmModal removal={removal} busy={busy} errorMessage={errorMessage} />
    </>
  )
}
