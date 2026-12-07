import { useRef, useState } from 'react'
import type { DependencyGraph, DependencyValidation } from '../api/apiDependency.contract'
import type { InterfaceConfigItem } from '../api/interfaceConfig.api'

export const fieldDraftWarning = '有未应用的字段修改，确定放弃吗？'

type FieldAnchor = { scenarioId: string; type: 'relation' | 'step'; id: string }
type FieldScope = {
  version: string
  graph: DependencyGraph
  items: InterfaceConfigItem[]
  validation?: DependencyValidation | null
}
type FieldDraft = { scope: FieldScope; anchor: FieldAnchor; discard: () => void; dirty: boolean }

export type DependencyFieldEditor = {
  conflict: boolean
  start: (anchor: FieldAnchor, discard: () => void) => void
  markDirty: () => void
  clear: () => void
}

function hasAnchor(graph: DependencyGraph, anchor: FieldAnchor) {
  const scenario = graph.scenarios.find(item => item.scenarioId === anchor.scenarioId)
  return anchor.type === 'relation'
    ? scenario?.dependencies.some(item => item.dependencyId === anchor.id)
    : scenario?.steps.some(item => item.stepId === anchor.id)
}

export function useDependencyFieldDraft(scope: FieldScope) {
  const pending = useRef<FieldDraft | undefined>(undefined)
  const [draft, setDraft] = useState<FieldDraft>()
  function track(value?: FieldDraft) {
    pending.current = value
    setDraft(value)
  }
  const clear = () => track()
  const blocked = draft && (draft.scope.version !== scope.version || !hasAnchor(scope.graph, draft.anchor)) ? draft : undefined
  function discard() {
    const action = pending.current?.discard
    clear()
    action?.()
  }
  function leave() {
    if (pending.current?.dirty && !window.confirm(fieldDraftWarning)) return false
    discard()
    return true
  }
  const editor: DependencyFieldEditor = {
    conflict: Boolean(blocked),
    start: (anchor, reset) => track({ scope, anchor, discard: reset, dirty: false }),
    markDirty: () => {
      const value = pending.current
      if (value && !value.dirty) track({ ...value, dirty: true })
    },
    clear,
  }
  return { active: Boolean(draft), dirty: Boolean(draft?.dirty), conflict: editor.conflict, editor,
    scope: blocked?.scope ?? scope, discard, leave }
}
