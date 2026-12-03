import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import type { RevisionAttachment } from '../hooks/useRevisionAttachments'
import { RevisionSidePanel } from './RevisionSidePanel'

type Props = {
  host?: HTMLElement | null
  projectId?: string
  value: string
  onChange: (value: string) => void
  attachments?: RevisionAttachment[]
  onAddAttachment?: (attachment: RevisionAttachment) => void
  onRemoveAttachment?: (fileId: string) => void
  onSubmit: (connectionId: string) => void
  onCancel: () => void
  loading: boolean
}

/** 阅读态由右侧阶段栏接管优化面板；没有宿主时仍渲染在正文下方。 */
export function RevisionPanel({ host, ...panelProps }: Props) {
  const overlayRef = useRef<HTMLDivElement>(null)
  const [footerContainer, setFooterContainer] = useState<HTMLDivElement | null>(null)
  // 面板覆盖阶段详情时，把被遮住的栏内内容移出焦点顺序；关闭后恢复。
  useEffect(() => {
    const overlay = overlayRef.current
    const root = overlay?.parentElement
    if (!overlay || !root) return
    const covered = Array.from(root.children).filter(element => element !== overlay && !element.hasAttribute('inert'))
    covered.forEach(element => element.setAttribute('inert', ''))
    overlay.focus({ preventScroll: true })
    return () => covered.forEach(element => element.removeAttribute('inert'))
  }, [host])
  const panel = <RevisionSidePanel {...panelProps} rail={Boolean(host)} {...(host ? { footerContainer } : {})} />
  if (!host) return panel
  return createPortal(
    <div className="revision-rail-overlay absolute inset-0 z-20 flex min-h-0 flex-col bg-[var(--app-surface)] max-narrow:static" ref={overlayRef} tabIndex={-1}>
      {panel}
      <div className="revision-rail-footer flex flex-none justify-end border-t border-[var(--app-surface-border)] bg-[var(--app-list-toolbar-bg)] px-3 py-2" ref={setFooterContainer} />
    </div>,
    host,
  )
}
