import { useEffect } from 'react'
import { UNSAVED_NAVIGATION_EVENT } from '@/shared/utils/unsavedChanges'

export function useInterfaceSelectionGuard(dirty: boolean, message = '有未提交的接口选择，确定放弃并离开吗？') {
  useEffect(() => {
    if (!dirty) return
    const discard = () => window.confirm(message)
    const unload = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = '' }
    const navigation = (event: Event) => { if (!discard()) event.preventDefault() }
    const historyIndex = window.history.state?.idx
    let restoring = false
    const popState = (event: PopStateEvent) => {
      if (restoring) { restoring = false; event.stopImmediatePropagation(); return }
      const nextIndex = event.state?.idx
      if (typeof historyIndex !== 'number' || typeof nextIndex !== 'number' || nextIndex === historyIndex || discard()) return
      event.stopImmediatePropagation()
      restoring = true
      window.history.go(historyIndex - nextIndex)
    }
    window.addEventListener('beforeunload', unload)
    window.addEventListener(UNSAVED_NAVIGATION_EVENT, navigation)
    window.addEventListener('popstate', popState, true)
    return () => {
      window.removeEventListener('beforeunload', unload)
      window.removeEventListener(UNSAVED_NAVIGATION_EVENT, navigation)
      window.removeEventListener('popstate', popState, true)
    }
  }, [dirty, message])
}
