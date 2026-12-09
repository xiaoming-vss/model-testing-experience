import { DesktopOutlined, MoonOutlined, SunOutlined } from '@ant-design/icons'
import { Button, Tooltip } from 'antd'
import { useEffect, useState } from 'react'
import { useThemeStore } from '@/shared/theme/theme.store'

const modes = {
  light: { label: '浅色', next: 'dark', icon: SunOutlined },
  dark: { label: '深色', next: 'system', icon: MoonOutlined },
  system: { label: '跟随系统', next: 'light', icon: DesktopOutlined },
} as const

export function ThemeSelect() {
  const preference = useThemeStore((state) => state.preference)
  const setPreference = useThemeStore((state) => state.setPreference)
  // tooltip 绝对定位在 body 上；视口变化后它按旧坐标残留，会把文档撑出横向滚动。
  // 尺寸变化时直接卸载弹层，稍后再挂回，避免把按钮和提示长期禁掉。
  const [hinted, setHinted] = useState(true)
  useEffect(() => {
    let rearm = 0
    const drop = () => {
      setHinted(false)
      window.clearTimeout(rearm)
      rearm = window.setTimeout(() => setHinted(true), 300)
    }
    window.addEventListener('resize', drop)
    return () => {
      window.clearTimeout(rearm)
      window.removeEventListener('resize', drop)
    }
  }, [])
  const mode = modes[preference]
  const Icon = mode.icon
  const label = `当前主题：${mode.label}，点击切换为${modes[mode.next].label}`
  const button = (
    <Button type="text" aria-label={label} icon={<Icon />} onClick={() => setPreference(mode.next)} />
  )
  if (!hinted) return button
  return <Tooltip title={label}>{button}</Tooltip>
}
