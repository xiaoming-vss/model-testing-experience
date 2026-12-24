import { useEffect, useRef } from 'react'
import { UNSAVED_NAVIGATION_EVENT } from '@/shared/utils/unsavedChanges'

export function useCandidateNavigationGuard(editingDirty: boolean, revisionDirty: boolean) {
  const closeConfirmed = useRef(false)
  useEffect(() => {
    if (!editingDirty && !revisionDirty) return
    const warn = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = '' }
    const navigation = (event: Event) => {
      if (!closeConfirmed.current && !window.confirm('有未保存的修改，确定放弃并离开吗？')) event.preventDefault()
    }
    const historyIndex = window.history.state?.idx
    let restoringHistory = false
    const popState = (event: PopStateEvent) => {
      if (restoringHistory) { restoringHistory = false; event.stopImmediatePropagation(); return }
      const nextIndex = event.state?.idx
      if (typeof historyIndex !== 'number' || typeof nextIndex !== 'number' || nextIndex === historyIndex) return
      if (!window.confirm('有未保存的修改，确定放弃并离开吗？')) {
        event.stopImmediatePropagation(); restoringHistory = true; window.history.go(historyIndex - nextIndex)
      }
    }
    window.addEventListener('beforeunload', warn)
    window.addEventListener(UNSAVED_NAVIGATION_EVENT, navigation)
    window.addEventListener('popstate', popState, true)
    return () => {
      window.removeEventListener('beforeunload', warn)
      window.removeEventListener(UNSAVED_NAVIGATION_EVENT, navigation)
      window.removeEventListener('popstate', popState, true)
    }
  }, [editingDirty, revisionDirty])
  return closeConfirmed
}
