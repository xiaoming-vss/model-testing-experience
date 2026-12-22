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

export function useOpenInterfaceTabs({
  projectId,
  draft,
  isCreate,
  activeInterfaceId,
  navigate,
  dirty,
}: {
  projectId: string
  draft: ApiInterface | null
  isCreate: boolean
  activeInterfaceId?: string
  navigate: (path: string) => void
  dirty: boolean
}) {
  const [tabs, setTabs] = useState<OpenInterfaceTab[]>(() => readProjectTabs(projectId))
  const [pendingNavigation, setPendingNavigation] = useState<(() => void) | null>(null)

  useEffect(() => {
    setPendingNavigation(null)
  }, [projectId, activeInterfaceId])

  useEffect(() => {
    setTabs(readProjectTabs(projectId))
  }, [projectId])

  useEffect(() => {
    if (!projectId || isCreate || !draft || draft.interfaceId !== activeInterfaceId) return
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
  }, [projectId, isCreate, activeInterfaceId, draft])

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
        navigate(`/asset-library/interfaces/${fallback.interfaceId}`)
      }
    },
    [projectId, activeInterfaceId, navigate],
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

  function confirmNavigation(action: () => void) {
    if (dirty) setPendingNavigation(() => action)
    else action()
  }

  function selectOpenTab(targetId: string) {
    if (targetId !== activeInterfaceId) confirmNavigation(() => navigate(`/asset-library/interfaces/${targetId}`))
  }

  function closeOpenTab(targetId: string) {
    if (targetId === activeInterfaceId) confirmNavigation(() => closeTab(targetId))
    else closeTab(targetId)
  }

  function createOpenTab() {
    if (isCreate) return
    confirmNavigation(() => navigate(draft?.softwareRepositoryId
      ? `/asset-library/interfaces/new?softwareRepositoryId=${encodeURIComponent(draft.softwareRepositoryId)}`
      : '/asset-library/interfaces/new'))
  }

  return {
    openTabs: tabs,
    confirmNavigation,
    selectOpenTab,
    closeOpenTab,
    createOpenTab,
    isTabNavigationPending: Boolean(pendingNavigation),
    cancelTabNavigation: () => setPendingNavigation(null),
    discardAndNavigate: () => {
      setPendingNavigation(null)
      pendingNavigation?.()
    },
    removeTabSilently,
  }
}
