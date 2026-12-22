import { Input, type InputRef } from 'antd'
import { useEffect, useRef, useState, type ReactNode, type RefObject } from 'react'

type Props = {
  ariaLabel: string
  placeholder: string
  className: string
  /** 外部快捷键需要聚焦输入框时传入。 */
  inputRef?: RefObject<InputRef | null>
  prefix?: ReactNode
  suffix?: ReactNode
  delayMs?: number
  /** 父级清空筛选时递增，让输入框同步清空。 */
  resetKey?: number
  onCommit: (value: string) => void
}

/**
 * 输入态留在组件内部，停止输入后才把值交给页面。
 * 这样每敲一个字不会重渲染整张列表，列表只在真正搜索时更新。
 */
export function DebouncedSearchInput({ ariaLabel, placeholder, className, inputRef, prefix, suffix, delayMs = 300, resetKey = 0, onCommit }: Props) {
  const ownRef = useRef<InputRef>(null)
  const ref = inputRef ?? ownRef
  const [value, setValue] = useState<string | null>(null)
  const commitRef = useRef(onCommit)
  useEffect(() => { commitRef.current = onCommit })

  useEffect(() => {
    // null 表示首次挂载或外部重置。用户主动清空时仍提交空字符串。
    if (value === null) return
    const timer = setTimeout(() => commitRef.current(value.trim()), delayMs)
    return () => clearTimeout(timer)
  }, [delayMs, value])

  useEffect(() => {
    setValue(null)
  }, [resetKey])

  return <Input
    ref={ref}
    className={className}
    allowClear
    prefix={prefix}
    suffix={suffix}
    aria-label={ariaLabel}
    placeholder={placeholder}
    value={value ?? ''}
    onChange={(event) => setValue(event.target.value)}
  />
}
