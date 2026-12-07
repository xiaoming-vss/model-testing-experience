import { useEffect, useId, useState } from 'react'
import { notify } from '@/shared/utils/toast'
import type { ApiConfigCaseView } from '../../utils/apiConfigDiagram'
import type { ApiConfigContractView } from '../../utils/apiConfigContract'
import styles from '../../styles/api-config.module.css'
import { apiConfigFieldId } from './apiConfigClasses'

export function prefersReducedMotion() {
  return typeof window.matchMedia === 'function' && window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

export function useApiConfigDetail(apiCase?: ApiConfigCaseView, contract?: ApiConfigContractView, focusField = false) {
  const idPrefix = useId()
  const [collapsedPaths, setCollapsedPaths] = useState<Set<string>>(new Set())
  const [jumpTarget, setJumpTarget] = useState<{ apiCase: ApiConfigCaseView; path: string } | null>(null)
  useEffect(() => {
    setCollapsedPaths(new Set())
    setJumpTarget(null)
  }, [apiCase])

  useEffect(() => {
    if (!apiCase || jumpTarget?.apiCase !== apiCase) return
    const row = document.getElementById(apiConfigFieldId(idPrefix, apiCase.key, 'response', jumpTarget.path))
    if (!row) return
    if (focusField) row.focus({ preventScroll: true })
    row.scrollIntoView?.({ block: 'center', behavior: prefersReducedMotion() ? 'auto' : 'smooth' })
    row.classList.add(styles.fieldFlash)
    const timer = window.setTimeout(() => row.classList.remove(styles.fieldFlash), 1250)
    return () => window.clearTimeout(timer)
  }, [apiCase, focusField, idPrefix, jumpTarget])

  function onTogglePath(path: string) {
    setCollapsedPaths((current) => {
      const next = new Set(current)
      if (next.has(path)) next.delete(path)
      else next.add(path)
      return next
    })
  }

  function onJumpToKey(path: string) {
    const target = contract?.response.find((row) => row.path === path)
    if (!apiCase || !target) return
    setCollapsedPaths((current) => {
      const next = new Set(current)
      target.ancestorPaths.forEach((ancestor) => next.delete(ancestor))
      return next
    })
    setJumpTarget({ apiCase, path })
  }

  function onCopyPath() {
    if (!apiCase) return
    if (!navigator.clipboard) {
      notify.error('复制失败，请手动选择路径')
      return
    }
    void navigator.clipboard.writeText(apiCase.path)
      .then(() => notify.success('接口路径已复制'))
      .catch(() => notify.error('复制失败，请手动选择路径'))
  }

  return { idPrefix, collapsedPaths, onTogglePath, onJumpToKey, onCopyPath }
}
