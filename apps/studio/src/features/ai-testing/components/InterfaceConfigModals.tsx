import { Modal } from 'antd'
import type { ConfigSaveSource, InterfaceConfigWorkspaceProps } from '../hooks/useConfigWorkspace'
import type { addCommand, useRemovalFlow } from '../hooks/useInterfaceConfigAside'
import type { useLegacySourcesController } from '../hooks/useLegacySourcesController'
import { RemovalConfirmModal } from './InterfaceConfigNotices'
import { InterfaceLibraryPickerModal } from './InterfaceLibraryPickerModal'
import { LegacyMatchHistoryModal } from './LegacyMatchHistoryModal'
import { LegacySourcesPanel } from './LegacySourcesPanel'
import configStyles from '../styles/interface-config-workspace.module.css'

export type PickerSession = {
  sessionId: string
  requirementId: string
  viewKey: string
  candidateId?: string
  source?: ConfigSaveSource
  existingInterfaceIds: readonly string[]
}

export function WorkspaceModals({
  projectId, requirementId, actorId, listIds, pickerSession, pickerVersionChanged, uncertainAdd, busy, errorMessage,
  removal, legacy, extractionFailureRunId, chooseConnection,
  onReplayAdd, onClosePicker, onAddInterfaces, onOpenLegacyExtraction,
}: {
  projectId: string
  requirementId: string
  actorId?: string
  listIds: readonly string[]
  pickerSession?: PickerSession
  pickerVersionChanged: boolean
  uncertainAdd?: ReturnType<typeof addCommand>
  busy: boolean
  errorMessage?: string
  removal: ReturnType<typeof useRemovalFlow>
  legacy: ReturnType<typeof useLegacySourcesController>
  extractionFailureRunId?: string
  chooseConnection: InterfaceConfigWorkspaceProps['chooseConnection']
  onReplayAdd: () => Promise<void>
  onClosePicker: () => void
  onAddInterfaces: (interfaceIds: string[]) => Promise<boolean>
  onOpenLegacyExtraction?: InterfaceConfigWorkspaceProps['onOpenLegacyExtraction']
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
      <Modal open={legacy.modalOpen} title="历史接口配置来源" width={760} footer={null} destroyOnHidden
        className={`tp-surface ${configStyles.surface}`} onCancel={() => legacy.setModalOpen(false)}>
        <LegacySourcesPanel {...legacy.panelProps} compact />
      </Modal>
      {legacy.matchModal ? (
        <LegacyMatchHistoryModal
          open
          projectId={projectId}
          requirementId={requirementId}
          actorId={actorId}
          runId={legacy.matchModal.runId}
          expectedConfirmationId={legacy.matchModal.expectedConfirmationId}
          failureAttemptId={extractionFailureRunId}
          chooseConnection={chooseConnection}
          onClose={() => legacy.setMatchModal(undefined)}
          onOpenExtraction={target => {
            legacy.setMatchModal(undefined)
            onOpenLegacyExtraction?.(target)
          }}
        />
      ) : null}
    </>
  )
}
