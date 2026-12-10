import { api, listItems } from '@/services/api'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { LlmConnectionSelectModal } from '../components/LlmConnectionSelectModal'

export function usePersonalLlmChoice(projectId?: string, runOptions?: {
  render: (open: boolean) => ReactNode
  confirmDisabled: boolean
}) {
  const [instruction, setInstruction] = useState('')
  const [showInstruction, setShowInstruction] = useState(false)
  const [instructionCopy, setInstructionCopy] = useState<{ label?: string; placeholder?: string }>({})
  const [open, setOpen] = useState(false)
  const [showCheckpointOption, setShowCheckpointOption] = useState(false)
  const [checkpointEnabled, setCheckpointEnabled] = useState(true)
  const pending = useRef<{ resolve: (choice: { connectionId: string; checkpointEnabled: boolean; instruction: string }) => void; reject: (error: Error) => void; cleanup: () => void } | null>(null)
  function settlePending(entry: typeof pending.current, error: Error, closeModal = true) {
    if (!entry || pending.current !== entry) return
    pending.current = null
    entry.cleanup()
    if (closeModal) setOpen(false)
    entry.reject(error)
  }
  function cancel() {
    settlePending(pending.current, new Error('已取消操作'))
  }
  useEffect(() => () => {
    settlePending(pending.current, new Error('页面已关闭'))
  }, [projectId])
  async function requestChoice(withCheckpoint: boolean, withInstruction = false, alwaysConfirm = false, signal?: AbortSignal) {
    if (!projectId) return Promise.reject(new Error('项目尚未加载'))
    if (signal?.aborted) return Promise.reject(new Error('页面已关闭'))
    if (!alwaysConfirm) {
      const connections = listItems(await api.getLlmConnections(projectId)).filter(c => c.status === 'active')
      if (signal?.aborted) return Promise.reject(new Error('页面已关闭'))
      if (!withCheckpoint && !withInstruction && connections.length === 1) return { connectionId: connections[0].connectionId, checkpointEnabled: false, instruction: '' }
    }
    settlePending(pending.current, new Error('已取消上一次操作'), false)
    setShowInstruction(withInstruction)
    setInstruction('')
    setShowCheckpointOption(withCheckpoint)
    setCheckpointEnabled(withCheckpoint)
    setOpen(true)
    return new Promise<{ connectionId: string; checkpointEnabled: boolean; instruction: string }>((resolve, reject) => {
      const onAbort = () => settlePending(entry, new Error('页面已关闭'))
      const entry = {
        resolve,
        reject,
        cleanup: () => signal?.removeEventListener('abort', onAbort),
      }
      pending.current = entry
      signal?.addEventListener('abort', onAbort, { once: true })
    })
  }
  async function choose(options?: { alwaysConfirm?: boolean; signal?: AbortSignal }) {
    return (await requestChoice(false, false, options?.alwaysConfirm, options?.signal)).connectionId
  }
  function chooseRun(withCheckpoint = true, copy: { label?: string; placeholder?: string } = {}) { setInstructionCopy(copy); return requestChoice(withCheckpoint, true) }
  const dialog = <LlmConnectionSelectModal key={projectId} open={open} projectId={projectId} onClose={cancel}
    confirmDisabled={showInstruction && runOptions?.confirmDisabled}
    instruction={instruction} instructionLabel={instructionCopy.label} instructionPlaceholder={instructionCopy.placeholder} onInstructionChange={showInstruction ? setInstruction : undefined}
    showCheckpointOption={showCheckpointOption} checkpointEnabled={checkpointEnabled} onCheckpointEnabledChange={setCheckpointEnabled} onConfirm={id => {
    const entry = pending.current
    pending.current = null
    entry?.cleanup()
    setOpen(false)
    entry?.resolve({ connectionId: id, checkpointEnabled, instruction })
  }}>{showInstruction ? runOptions?.render(open) : null}</LlmConnectionSelectModal>
  return { choose, chooseRun, dialog }
}
