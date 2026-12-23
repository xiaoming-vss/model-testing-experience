import { RightOutlined } from '@ant-design/icons'
import { Link } from 'react-router-dom'

export function UiBreadcrumb({ name, suite = false }: { name: string; suite?: boolean }) {
  return <nav aria-label="面包屑" className="flex min-w-0 items-center gap-[7px]">
    <Link className="shrink-0 rounded-[5px] px-[5px] text-[13px] leading-6 text-[var(--srf-accent)] hover:bg-[var(--srf-accent-soft)] hover:text-[var(--srf-accent-strong)] hover:underline focus-visible:outline-2 focus-visible:outline-[var(--srf-accent)]"
      to={suite ? '/testing?tab=ui' : '/asset-library?tab=ui-cases'}>{suite ? 'UI 测试' : 'UI 用例库'}</Link>
    <RightOutlined className="shrink-0 text-[10px] text-[var(--srf-text-muted)]" />
    <strong aria-current="page" className="truncate text-[15px]" title={name}>{name}</strong>
  </nav>
}
