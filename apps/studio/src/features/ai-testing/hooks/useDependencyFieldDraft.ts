import { useCallback, useRef, useState } from 'react'

export const fieldDraftWarning = '有未应用的字段修改，确定放弃吗？'
export type TrackFieldDraft = (discard?: () => void) => void

export function useDependencyFieldDraft() {
  const pending = useRef<() => void>(undefined)
  const [dirty, setDirty] = useState(false)
  const track: TrackFieldDraft = useCallback(discard => {
    pending.current = discard
    setDirty(Boolean(discard))
  }, [])

  function discard() {
    const action = pending.current
    track()
    action?.()
  }

  function leave() {
    if (!pending.current) return true
    if (!window.confirm(fieldDraftWarning)) return false
    discard()
    return true
  }

  return { dirty, track, discard, leave }
}
