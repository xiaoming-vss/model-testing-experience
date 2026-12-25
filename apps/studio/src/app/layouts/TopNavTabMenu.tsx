import {
  Fragment,
  useEffect,
  useRef,
  type FocusEvent as ReactFocusEvent,
  type KeyboardEvent as ReactKeyboardEvent,
  type MouseEvent as ReactMouseEvent,
  type PointerEvent as ReactPointerEvent,
} from 'react'
import { Link } from 'react-router-dom'
import { Popover } from 'antd'
import { SidebarIcon, type SidebarIconName } from './SidebarIcon'
import topNavStyles from '../styles/top-nav.module.css'

export type TopNavTabItem<Key extends string> = { key: Key; label: string; group?: string }

type TopNavTabMenuProps<Key extends string> = {
  label: string
  menuLabel: string
  icon: SidebarIconName
  items: readonly [TopNavTabItem<Key>, ...TopNavTabItem<Key>[]]
  activeKey: Key | null
  hrefForItem: (key: Key) => string
  triggerHref?: string
  open: boolean
  onOpenChange: (open: boolean) => void
}

/**
 * 顶部一级入口的二级页签浮层：默认只显示入口，悬停展开页签。
 * 测试、资产库和基础服务共用这套交互，避免每个入口各写一份键盘与触屏逻辑。
 */
export function TopNavTabMenu<Key extends string>({
  label,
  menuLabel,
  icon,
  items,
  activeKey,
  hrefForItem,
  triggerHref,
  open,
  onOpenChange,
}: TopNavTabMenuProps<Key>) {
  const triggerRef = useRef<HTMLAnchorElement>(null)
  const menuRef = useRef<HTMLElement>(null)
  const focusMenuOnOpenRef = useRef(false)
  const pointerTypeRef = useRef('')
  const suppressHoverOpenRef = useRef(false)
  const onOpenChangeRef = useRef(onOpenChange)

  useEffect(() => {
    onOpenChangeRef.current = onOpenChange
  }, [onOpenChange])

  const resolvedTriggerHref = triggerHref ?? hrefForItem(activeKey ?? items[0].key)

  useEffect(() => {
    if (!open || !focusMenuOnOpenRef.current) return
    let frame = 0
    function focusWhenReady() {
      const links = Array.from(menuRef.current?.querySelectorAll<HTMLAnchorElement>('a') ?? [])
      if (!links.length) {
        frame = window.requestAnimationFrame(focusWhenReady)
        return
      }
      focusMenuOnOpenRef.current = false
      const index = items.findIndex(item => item.key === activeKey)
      links[Math.max(0, Math.min(index, links.length - 1))]?.focus()
    }
    frame = window.requestAnimationFrame(focusWhenReady)
    return () => window.cancelAnimationFrame(frame)
  }, [open, activeKey, items])

  useEffect(() => {
    if (!open) return
    function handlePointerDown(event: PointerEvent) {
      const target = event.target
      if (!(target instanceof Element)) return
      if (target.closest('.top-nav-menu-trigger, .top-nav-menu-popover')) return
      onOpenChangeRef.current(false)
    }
    function handleEscape(event: KeyboardEvent) {
      if (event.key === 'Escape') onOpenChangeRef.current(false)
    }
    document.addEventListener('pointerdown', handlePointerDown)
    document.addEventListener('keydown', handleEscape)
    return () => {
      document.removeEventListener('pointerdown', handlePointerDown)
      document.removeEventListener('keydown', handleEscape)
    }
  }, [open])

  function menuLinks() {
    return Array.from(menuRef.current?.querySelectorAll<HTMLAnchorElement>('a') ?? [])
  }

  function handleTriggerKeyDown(event: ReactKeyboardEvent<HTMLAnchorElement>) {
    if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return
    event.preventDefault()
    focusMenuOnOpenRef.current = true
    onOpenChange(true)
  }

  function handleMenuKeyDown(event: ReactKeyboardEvent<HTMLElement>) {
    if (event.key === 'Escape') {
      event.preventDefault()
      onOpenChange(false)
      triggerRef.current?.focus()
      return
    }
    const links = menuLinks()
    const index = links.indexOf(document.activeElement as HTMLAnchorElement)
    if (index < 0) return
    const next = event.key === 'Home' ? 0
      : event.key === 'End' ? links.length - 1
        : event.key === 'ArrowRight' || event.key === 'ArrowDown' ? (index + 1) % links.length
          : event.key === 'ArrowLeft' || event.key === 'ArrowUp' ? (index - 1 + links.length) % links.length
            : -1
    if (next < 0) return
    event.preventDefault()
    links[next].focus()
  }

  function handleMenuBlur(event: ReactFocusEvent<HTMLElement>) {
    if (!event.currentTarget.contains(event.relatedTarget as Node | null)) onOpenChange(false)
  }

  function handleTriggerPointerDown(event: ReactPointerEvent<HTMLAnchorElement>) {
    pointerTypeRef.current = event.pointerType
  }

  function handleTriggerClick(event: ReactMouseEvent<HTMLAnchorElement>) {
    if (event.detail === 0) {
      onOpenChange(false)
      return
    }
    // 触屏没有 hover：点按仍进入默认页，同时展开页签供下一次选择。
    if (pointerTypeRef.current === 'touch' || !open) {
      onOpenChange(true)
      return
    }
    onOpenChange(false)
  }

  function handleOpenChange(nextOpen: boolean) {
    // 点击页签后鼠标仍停在浮层上，rc-trigger 会因 popup mouseenter 再次打开；
    // 短暂忽略这段 hover 重开，让页面直接露出切换后的内容。
    if (nextOpen && suppressHoverOpenRef.current) return
    onOpenChange(nextOpen)
  }

  function handleSelectTab() {
    suppressHoverOpenRef.current = true
    onOpenChange(false)
    triggerRef.current?.focus({ preventScroll: true })
    window.setTimeout(() => { suppressHoverOpenRef.current = false }, 300)
  }

  const menu = <nav ref={menuRef} className="top-nav-menu flex items-center gap-1" aria-label={menuLabel}
    onKeyDown={handleMenuKeyDown} onBlur={handleMenuBlur}>
    {items.map((item, index) => {
      const startsGroup = Boolean(item.group && item.group !== items[index - 1]?.group)
      return (
        <Fragment key={item.key}>
          {startsGroup && index > 0 ? <span className="mx-1 h-[18px] w-px flex-none bg-[var(--app-shell-divider)]" aria-hidden="true" /> : null}
          <Link to={hrefForItem(item.key)}
            className="top-nav-menu-link inline-flex h-[34px] items-center justify-center whitespace-nowrap rounded-lg border border-transparent px-4 text-[13px] leading-5 text-[var(--srf-text-secondary)] transition-[background-color,border-color,color] duration-[140ms] hover:bg-[var(--srf-list-row-hover)] hover:text-[var(--srf-text)] aria-[current=page]:border-[var(--app-accent-border)] aria-[current=page]:bg-[var(--app-accent-surface)] aria-[current=page]:font-semibold aria-[current=page]:text-[var(--app-accent)] focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-[var(--app-accent)]"
            aria-current={activeKey === item.key ? 'page' : undefined}
            onClick={handleSelectTab}>
            {item.label}
          </Link>
        </Fragment>
      )
    })}
  </nav>

  return <Popover
    open={open}
    onOpenChange={handleOpenChange}
    trigger={['hover']}
    placement="bottom"
    arrow={{ pointAtCenter: true }}
    mouseEnterDelay={0.08}
    mouseLeaveDelay={0.18}
    content={menu}
    classNames={{ root: 'top-nav-menu-popover' }}
    styles={{ container: { padding: 8, border: '1px solid var(--app-glass-border-strong)', borderRadius: 12 } }}
  >
    <Link ref={triggerRef} to={resolvedTriggerHref}
      className={`sidebar-link top-nav-menu-trigger ${topNavStyles.link} group relative z-[1] inline-flex h-[52px] max-[1200px]:h-9 flex-none items-center gap-1.5 whitespace-nowrap px-3 text-[13px] leading-none text-[var(--app-shell-text-muted)] transition-colors hover:text-[var(--mac-glass-text)] focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-[var(--mac-glass-blue)] max-[540px]:px-2${activeKey ? ' is-active font-semibold text-[var(--app-accent)]' : ''}`}
      aria-current={activeKey ? 'page' : undefined}
      aria-expanded={open}
      title={label}
      onKeyDown={handleTriggerKeyDown}
      onPointerDown={handleTriggerPointerDown}
      onClick={handleTriggerClick}>
      <SidebarIcon name={icon} />
      <span className="sidebar-link-label">{label}</span>
      {activeKey ? <span className="top-nav-menu-active-dot h-[5px] w-[5px] flex-none rounded-full bg-[var(--app-accent)]" aria-hidden="true" /> : null}
      <svg className="top-nav-menu-caret h-2 w-2 flex-none opacity-80 transition-transform duration-150 group-aria-expanded:rotate-180" viewBox="0 0 10 10" fill="currentColor" aria-hidden="true" focusable="false">
        <path d="M2 3.25 5 6.75 8 3.25Z" />
      </svg>
    </Link>
  </Popover>
}
