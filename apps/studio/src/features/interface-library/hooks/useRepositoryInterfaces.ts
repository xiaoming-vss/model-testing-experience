import { useQueries } from '@tanstack/react-query'
import { useEffect, useLayoutEffect, useMemo, useRef } from 'react'
import { listItems, listTotal } from '@/services/api'
import { interfaceLibraryApi } from '../api/interfaceLibrary.api'
import type { ApiInterfaceListItem, SoftwareRepository } from '../types'
import type { SoftwareRepositoryTreeView } from './useSoftwareRepositoryTreeView'

const ALL_PAGE_SIZE = 200
const ALL_MAX_PAGES = 50

async function loadAllRepositoryInterfaces(softwareRepositoryId: string) {
  const all: ApiInterfaceListItem[] = []
  let total: number
  let page = 1
  do {
    const response = await interfaceLibraryApi.getSoftwareRepositoryApiInterfaces(
      softwareRepositoryId,
      {
        page,
        pageSize: ALL_PAGE_SIZE,
      },
    )
    const items = listItems(response) as ApiInterfaceListItem[]
    all.push(...items)
    total = listTotal(response) || all.length
    if (!items.length) break
    page += 1
  } while (all.length < total && page <= ALL_MAX_PAGES)
  return Object.assign(all, { items: all, total })
}

export function useRepositoryInterfaces(
  repositories: SoftwareRepository[],
  collapsedRepositories: Set<string>,
) {
  const expandedRepositories = useMemo(
    () =>
      repositories.filter(
        repository =>
          !collapsedRepositories.has(repository.softwareRepositoryId),
      ),
    [collapsedRepositories, repositories],
  )
  const childQueries = useQueries({
    queries: expandedRepositories.map(repository => ({
      queryKey: ['apiInterfaces', 'tree', repository.softwareRepositoryId, 'all'],
      queryFn: () => loadAllRepositoryInterfaces(repository.softwareRepositoryId),
      staleTime: 30_000,
    })),
  })
  const childrenByRepository = useMemo(() => {
    const result = new Map<
      string,
      {
        items: ApiInterfaceListItem[]
        loading: boolean
        failed: boolean
      }
    >()
    expandedRepositories.forEach((repository, index) => {
      const query = childQueries[index]
      result.set(repository.softwareRepositoryId, {
        items: listItems(query?.data) as ApiInterfaceListItem[],
        loading: Boolean(query?.isLoading),
        failed: Boolean(query?.isError),
      })
    })
    return result
  }, [childQueries, expandedRepositories])

  return childrenByRepository
}

export function useTreeScroll(scrollTopRef: SoftwareRepositoryTreeView['scrollTopRef']) {
  const scrollAreaRef = useRef<HTMLDivElement>(null)
  const scrollIdleTimerRef = useRef<number | null>(null)
  // The tree is rebuilt whenever another interface loads; put the list back where the user left it.
  useLayoutEffect(() => {
    if (scrollAreaRef.current) scrollAreaRef.current.scrollTop = scrollTopRef.current
  }, [scrollTopRef])
  useEffect(() => () => {
    if (scrollIdleTimerRef.current !== null) {
      window.clearTimeout(scrollIdleTimerRef.current)
    }
  }, [])

  function handleTreeScroll(event: React.UIEvent<HTMLDivElement>) {
    scrollTopRef.current = event.currentTarget.scrollTop
    const node = event.currentTarget
    node.dataset.scrolling = 'true'
    if (scrollIdleTimerRef.current !== null) {
      window.clearTimeout(scrollIdleTimerRef.current)
    }
    scrollIdleTimerRef.current = window.setTimeout(() => {
      delete node.dataset.scrolling
      scrollIdleTimerRef.current = null
    }, 900)
  }

  return { scrollAreaRef, handleTreeScroll }
}
