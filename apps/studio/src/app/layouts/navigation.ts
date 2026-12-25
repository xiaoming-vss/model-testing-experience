import { resolveTestingTab } from '@/app/layouts/testingTab'

export function testingTabForLocation(pathname: string, search: string) {
  return pathname.startsWith('/test-orders') ? 'orders'
    : pathname.startsWith('/bugs') ? 'bugs'
      : pathname.startsWith('/api-automation') ? 'api'
        : pathname.startsWith('/ui-automation') ? 'ui'
        : pathname.startsWith('/performance') ? 'perf'
          : pathname === '/testing'
            ? resolveTestingTab(new URLSearchParams(search).get('tab')) : null
}

export type AssetLibraryTab = 'cases' | 'ui-cases' | 'interfaces' | 'elements' | 'repositories' | 'test-data'

export const ASSET_LIBRARY_TABS = [
  { key: 'cases', label: '用例库' },
  { key: 'ui-cases', label: 'UI 用例库' },
  { key: 'interfaces', label: '接口库' },
  { key: 'elements', label: '元素库' },
  { key: 'repositories', label: '软件仓库' },
  { key: 'test-data', label: '测试数据' },
] as const satisfies readonly { key: AssetLibraryTab; label: string }[]

export function resolveAssetLibraryTab(value: string | null): AssetLibraryTab {
  if (value === 'apps') return 'repositories'
  return ASSET_LIBRARY_TABS.find(tab => tab.key === value)?.key ?? 'cases'
}

export function assetTabForLocation(pathname: string, search: string): AssetLibraryTab | null {
  if (pathname.startsWith('/ui-cases/')) return 'ui-cases'
  if (!pathname.startsWith('/asset-library')) return null
  if (pathname.startsWith('/asset-library/interfaces')) return 'interfaces'
  return resolveAssetLibraryTab(new URLSearchParams(search).get('tab'))
}

// Order follows the visible top-level navigation; null denotes an unrelated page.
// 迭代与需求 0 → 功能测试 1 → API测试 2 → UI测试 3 → 性能测试 4 → Bug列表 5 → 基础服务 6
export function navigationIndex(pathname: string, search: string, bugOnly: boolean): number | null {
  const testingTab = testingTabForLocation(pathname, search)
  if (bugOnly) return testingTab === 'bugs' ? 5 : null
  if (pathname.startsWith('/projects') || pathname.startsWith('/requirements')) return 0
  const assetTab = assetTabForLocation(pathname, search)
  if (testingTab === 'orders' || assetTab === 'cases') return 1
  if (testingTab === 'api' || assetTab === 'interfaces') return 2
  if (testingTab === 'ui' || assetTab === 'ui-cases' || assetTab === 'elements') return 3
  if (testingTab === 'perf') return 4
  if (testingTab === 'bugs') return 5
  if (assetTab === 'repositories' || assetTab === 'test-data' || pathname.startsWith('/base-services')) return 6
  return null
}
