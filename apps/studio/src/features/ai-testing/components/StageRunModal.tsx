import { Button, Modal } from 'antd'
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { ProjectActionButton } from '@/domain/projects/components/ProjectActionButton'
import { useExecutionConfig, type ExecutionConfigOptions, type ExecutionConfigResult } from '../hooks/useExecutionConfig'
import taskStyles from '../styles/ai-task-detail.module.css'
import { ExecutionConfigSection } from './ExecutionConfigSection'

export type StageRunModalProps = Omit<ExecutionConfigOptions, 'enabled'> & {
  open: boolean
  title: string
  okText?: string
  showInstruction?: boolean
  confirmLoading?: boolean
  confirmDisabled?: boolean
  confirmDisabledReason?: string
  children?: ReactNode
  onCancel: () => void
  onConfirm: (result: ExecutionConfigResult) => void | Promise<void>
}

export function StageRunModal({
  open, title, okText = '开始生成', showInstruction = true, confirmLoading, confirmDisabled,
  confirmDisabledReason, children, onCancel, onConfirm, ...options
}: StageRunModalProps) {
  const config = useExecutionConfig({ ...options, enabled: open })
  const disabled = confirmLoading || confirmDisabled || !config.ready
  return <Modal open={open} title={title} width={520} centered destroyOnHidden mask={{ closable: false }}
    rootClassName={taskStyles.scope} onCancel={onCancel} closable={!confirmLoading} keyboard={!confirmLoading}
    footer={<div className="grid grid-cols-[1fr_auto_auto] items-center gap-2">
      <span className="text-left text-xs text-[var(--srf-text-muted,var(--app-surface-text-muted))]">
        {disabled && (confirmDisabledReason || config.blockingReason)}
      </span>
      <Button disabled={confirmLoading} onClick={onCancel}>取消</Button>
      <ProjectActionButton action="execute" projectId={options.projectId} type="primary" loading={confirmLoading}
        disabled={disabled} onClick={() => { if (!disabled) void onConfirm(config.getResult()) }}>
        {okText}
      </ProjectActionButton>
    </div>}>
    <div className="grid gap-4">
      {children}
      <ExecutionConfigSection config={config} showInstruction={showInstruction} disabled={confirmLoading}
        withTopDivider={Boolean(children)} onNavigateAway={onCancel} />
    </div>
  </Modal>
}

export type StageRunPromptOptions = Pick<StageRunModalProps,
  'title' | 'okText' | 'showInstruction' | 'gitlabMode' | 'gitlabInstances'> & {
  summary?: ReactNode
  signal?: AbortSignal
}

// eslint-disable-next-line react-refresh/only-export-components -- Keep the promise adapter beside its declarative dialog.
export function useStageRunPrompt(projectId?: string) {
  const [dialog, setDialog] = useState<ReactNode>(null)
  const pending = useRef<(() => void) | null>(null)
  const sequence = useRef(0)
  useEffect(() => () => pending.current?.(), [projectId])

  const prompt = useCallback(({ summary, signal, ...options }: StageRunPromptOptions) => {
    return new Promise<ExecutionConfigResult>((resolve, reject) => {
      if (signal?.aborted) return reject(new Error('页面已关闭'))
      pending.current?.()
      function finish(result?: ExecutionConfigResult, reason = '已取消操作') {
        if (pending.current !== abort) return
        signal?.removeEventListener('abort', abort)
        pending.current = null
        setDialog(null)
        if (result) resolve(result)
        else reject(new Error(reason))
      }
      function abort() { finish(undefined, '页面已关闭') }
      pending.current = abort
      signal?.addEventListener('abort', abort, { once: true })
      setDialog(<StageRunModal key={++sequence.current} open projectId={projectId} {...options}
        onCancel={() => finish()} onConfirm={result => finish(result)}>{summary}</StageRunModal>)
    })
  }, [projectId])
  return { prompt, dialog }
}
