import { useCallback, useEffect, useState } from 'react'
import type { ApiInterface } from '../types'

export interface OpenInterfaceTab {
  interfaceId: string
  name: string
  method: string
  path: string
}

const projectTabsStore = new Map<string, OpenInterfaceTab[]>()

function readProjectTabs(projectId: string): OpenInterfaceTab[] {
  return projectTabsStore.get(projectId) ?? []
}

function writeProjectTabs(projectId: string, tabs: OpenInterfaceTab[]) {
  projectTabsStore.set(projectId, tabs)
}

/** 仅用于测试重置模块级标签缓存。 */
export function clearOpenInterfaceTabs() {
  projectTabsStore.clear()
}

export function useOpenInterfaceTabs({
  projectId,
  draft,
  isCreate,
  activeInterfaceId,
  onNavigateInterface,
}: {
  projectId: string
  draft: ApiInterface | null
  isCreate: boolean
  activeInterfaceId?: string
  onNavigateInterface: (interfaceId: string) => void
}) {
  const [tabs, setTabs] = useState<OpenInterfaceTab[]>(() => readProjectTabs(projectId))

  useEffect(() => {
    setTabs(readProjectTabs(projectId))
  }, [projectId])

  useEffect(() => {
    if (!projectId || isCreate || !draft?.interfaceId) return
    const nextEntry: OpenInterfaceTab = {
      interfaceId: draft.interfaceId,
      name: draft.name || draft.path || '未命名接口',
      method: draft.method || 'GET',
      path: draft.path || '',
    }
    setTabs(previous => {
      const existingIndex = previous.findIndex(item => item.interfaceId === nextEntry.interfaceId)
      const next = existingIndex >= 0
        ? previous.map((item, idx) => (idx === existingIndex ? nextEntry : item))
        : [...previous, nextEntry]
      writeProjectTabs(projectId, next)
      return next
    })
  }, [projectId, isCreate, draft?.interfaceId, draft?.name, draft?.method, draft?.path])

  const closeTab = useCallback(
    (targetId: string) => {
      const current = readProjectTabs(projectId)
      if (current.length <= 1) return
      const index = current.findIndex(item => item.interfaceId === targetId)
      if (index < 0) return
      const next = current.filter(item => item.interfaceId !== targetId)
      writeProjectTabs(projectId, next)
      setTabs(next)
      if (targetId === activeInterfaceId && next.length > 0) {
        const fallback = next[Math.min(index, next.length - 1)]
        onNavigateInterface(fallback.interfaceId)
      }
    },
    [projectId, activeInterfaceId, onNavigateInterface],
  )

  const removeTabSilently = useCallback(
    (targetId: string) => {
      const current = readProjectTabs(projectId)
      const next = current.filter(item => item.interfaceId !== targetId)
      writeProjectTabs(projectId, next)
      setTabs(next)
    },
    [projectId],
  )

  return {
    openTabs: tabs,
    closeTab,
    removeTabSilently,
  }
}
