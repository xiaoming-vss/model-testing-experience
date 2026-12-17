import type { ReactNode } from 'react'

export type SidebarIconName = 'navSprint' | 'testing' | 'assets' | 'navBug' | 'services'

// 顶部一级导航统一使用线性图标，与新版双栏工作台视觉对齐。
const shapes: Record<SidebarIconName, ReactNode> = {
  navSprint: <path d="M4 6h16M4 12h16M4 18h10" />,
  testing: <path d="M9 3h6M10 3v6l-4.5 7.8A2 2 0 0 0 7.2 20h9.6a2 2 0 0 0 1.7-3.2L14 9V3" />,
  navBug: (
    <>
      <path d="M8 9h8v6a4 4 0 0 1-8 0V9z" />
      <path d="M9 9V7a3 3 0 0 1 6 0v2" />
      <path d="M4 13h4m8 0h4" />
    </>
  ),
  assets: (
    <>
      <rect x="3" y="4" width="18" height="6" rx="1.5" />
      <rect x="3" y="14" width="18" height="6" rx="1.5" />
    </>
  ),
  services: (
    <>
      <circle cx="12" cy="12" r="3" />
      <path d="M12 2v3m0 14v3M4.9 4.9l2.1 2.1m10 10 2.1 2.1M2 12h3m14 0h3M4.9 19.1l2.1-2.1m10-10 2.1-2.1" />
    </>
  ),
}

export function SidebarIcon({ name }: { name: SidebarIconName }) {
  return (
    <svg
      className="sidebar-icon h-[15px] w-[15px] shrink-0"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      {shapes[name]}
    </svg>
  )
}
