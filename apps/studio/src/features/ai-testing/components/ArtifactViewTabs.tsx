import { CopyOutlined } from '@ant-design/icons'
import { message } from '@/shared/utils/feedback'
import { useLayoutEffect, useRef, useState, type KeyboardEventHandler, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { Button, Segmented } from 'antd'

/** 把产物操作放进弹窗标题栏右侧，标题左侧保留原有标题。 */
function useArtifactHeaderSlot() {
  const anchor = useRef<HTMLSpanElement>(null)
  const [target, setTarget] = useState<HTMLElement | null>(null)
  useLayoutEffect(() => {
    const title = anchor.current?.closest('.ant-modal')?.querySelector('.ant-modal-header')
    if (!title) return
    const slot = document.createElement('div')
    slot.className = 'ai-artifact-mode-slot shrink-0 font-normal'
    title.classList.add('ai-artifact-mode-heading', 'flex', 'flex-wrap', 'items-center', 'justify-between', 'gap-3', 'min-h-7', 'pr-11', 'max-[640px]:gap-2', '[&>:first-child:not(.ai-artifact-mode-slot)]:min-w-0', '[&>:first-child:not(.ai-artifact-mode-slot)]:flex-1')
    title.append(slot)
    setTarget(slot)
    return () => {
      slot.remove()
      if (!title.querySelector('.ai-artifact-mode-slot')) title.classList.remove('ai-artifact-mode-heading')
    }
  }, [])
  return { anchor, target }
}

function CopyButton({ copyText, copyLabel = '复制 JSON' }: { copyText?: string; copyLabel?: string }) {
  return <Button size="small" type="text" icon={<CopyOutlined />} aria-label={copyLabel} disabled={!copyText} onClick={async () => {
    try { await navigator.clipboard.writeText(copyText ?? ''); message.success('已复制') }
    catch { message.error('复制失败，请重试或手动选择复制') }
  }}>复制</Button>
}

/** 视图切换与复制本体，供标题栏或正文内工具条直接摆放。 */
export function ArtifactModeControls({ value, onChange, options, extra, copyText, copyLabel = '复制 JSON', ariaLabel = '内容展示方式', onKeyDown }: {
  copyText?: string
  copyLabel?: string
  ariaLabel?: string
  onKeyDown?: KeyboardEventHandler<HTMLDivElement>
  extra?: ReactNode
  value: string
  onChange: (value: string) => void
  options: { label: string; value: string }[]
}) {
  return <div className="ai-artifact-mode-controls flex items-center gap-2">
    {extra}
    {copyText !== undefined && <CopyButton copyText={copyText} copyLabel={copyLabel} />}
    <Segmented aria-label={ariaLabel} size="small" value={value} onChange={onChange} options={options} onKeyDown={onKeyDown}
      className={onKeyDown ? 'focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--app-review-focus-ring)]' : undefined} />
  </div>
}

export function ArtifactModeSwitch({ value, onChange, options, extra, copyText, copyLabel = '复制 JSON' }: {
  copyText?: string
  copyLabel?: string
  extra?: ReactNode
  value: string
  onChange: (value: string) => void
  options: { label: string; value: string }[]
}) {
  const { anchor, target } = useArtifactHeaderSlot()
  const control = <ArtifactModeControls value={value} onChange={onChange} options={options} extra={extra} copyText={copyText} copyLabel={copyLabel} />
  return <><span ref={anchor} hidden />{target ? createPortal(control, target) : <div className="ai-artifact-mode-toolbar flex shrink-0 justify-end mb-3">{control}</div>}</>
}
