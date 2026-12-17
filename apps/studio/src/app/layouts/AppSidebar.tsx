import { useLayoutEffect, useRef, useState } from 'react'
import { MtxLogo } from '@/shared/components/MtxLogo/MtxLogo'
import { Link, useLocation } from 'react-router-dom'
import { SidebarIcon, type SidebarIconName } from './SidebarIcon'
import {
  ASSET_LIBRARY_TABS,
  assetTabForLocation,
  testingTabForLocation,
  type AssetLibraryTab,
} from './navigation'
import { TopNavTabMenu } from './TopNavTabMenu'
import topNavStyles from '../styles/top-nav.module.css'
import { TESTING_TAB_OPTIONS } from '@/app/layouts/testingTab'
import {
  BASE_SERVICE_TABS,
  resolveBaseServiceTab,
  type BaseServiceTab,
} from '@/features/base-services/baseServiceTabs'

type TopNavMenuKey = 'testing' | 'assets' | 'services'

const SIDEBAR_LINK_CLASS = `sidebar-link ${topNavStyles.link} relative z-[1] inline-flex h-[52px] max-[1200px]:h-9 flex-none items-center gap-1.5 whitespace-nowrap px-3 text-[13px] leading-none text-[var(--app-shell-text-muted)] transition-colors hover:text-[var(--mac-glass-text)] focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-[var(--mac-glass-blue)] max-[540px]:px-2`

export function AppNavigationBrand({ bugOnly = false }: { bugOnly?: boolean }) {
  return <Link className="top-navigation-brand inline-flex h-[52px] flex-none items-center gap-2 text-[15px] font-bold text-[var(--mac-glass-text)] focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-[var(--mac-glass-blue)]" to={bugOnly ? '/testing?tab=bugs' : '/projects'} aria-label={bugOnly ? 'MTX Bug列表' : 'MTX 迭代'}>
    <MtxLogo size={32} /><span className="max-[540px]:hidden">MTX</span>
  </Link>
}

export function AppSidebar({ bugOnly = false }: { bugOnly?: boolean }) {
  const { pathname, search } = useLocation()
  const navigationRef = useRef<HTMLElement>(null)
  const indicatorRef = useRef<HTMLSpanElement>(null)
  const [openMenu, setOpenMenu] = useState<TopNavMenuKey | null>(null)

  useLayoutEffect(() => {
    const navigation = navigationRef.current
    const indicator = indicatorRef.current
    if (!navigation || !indicator) return

    const updateIndicator = () => {
      const active = navigation.querySelector<HTMLElement>('[aria-current="page"]')
      if (!active) {
        indicator.style.opacity = '0'
        return
      }
      const firstPlacement = indicator.style.opacity !== '1'
      if (firstPlacement) indicator.style.transition = 'none'
      indicator.style.width = `${active.offsetWidth}px`
      indicator.style.transform = `translateX(${active.offsetLeft}px)`
      indicator.style.opacity = '1'
      if (firstPlacement) {
        void indicator.offsetWidth
        indicator.style.removeProperty('transition')
      }
    }

    updateIndicator()
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(updateIndicator)
    observer?.observe(navigation)
    navigation.querySelectorAll('.sidebar-link').forEach(link => observer?.observe(link))
    window.addEventListener('resize', updateIndicator)
    return () => {
      observer?.disconnect()
      window.removeEventListener('resize', updateIndicator)
    }
  }, [pathname, search, bugOnly])
  const inRequirements = pathname.startsWith('/requirements')
  const inProjects = pathname.startsWith('/projects') || inRequirements
  const testingTab = testingTabForLocation(pathname, search)
  const assetTab = assetTabForLocation(pathname, search)
  const baseServiceTab = pathname.startsWith('/base-services')
    ? resolveBaseServiceTab(new URLSearchParams(search).get('tab'))
    : null
  const assetTriggerHref = pathname.startsWith('/asset-library/interfaces')
    ? `${pathname}${search}`
    : assetHref(assetTab ?? 'cases')
  function projectsHref() {
    const params = new URLSearchParams(pathname === '/projects' ? search : '')
    params.delete('board')
    const query = params.toString()
    return query ? `/projects?${query}` : '/projects'
  }
  function testingHref(tab: string) {
    const params = new URLSearchParams(pathname === '/testing' ? search : '')
    params.set('tab', tab)
    return `/testing?${params}`
  }
  function assetHref(tab: AssetLibraryTab) {
    const params = new URLSearchParams(pathname.startsWith('/asset-library') ? search : '')
    params.set('tab', tab)
    return `/asset-library?${params}`
  }
  function baseServicesHref(tab: BaseServiceTab) {
    const params = new URLSearchParams(pathname.startsWith('/base-services') ? search : '')
    params.set('tab', tab)
    return `/base-services?${params}`
  }
  function handleMenuOpenChange(key: TopNavMenuKey, nextOpen: boolean) {
    setOpenMenu(current => nextOpen ? key : current === key ? null : current)
  }

  function navLink(to: string, label: string, icon: SidebarIconName, active: boolean) {
    return <Link key={to} to={to} className={`${SIDEBAR_LINK_CLASS}${active ? ' is-active font-semibold text-[var(--app-accent)]' : ''}`}
      aria-current={active ? 'page' : undefined} title={label}>
      <SidebarIcon name={icon} />
      <span className="sidebar-link-label">{label}</span>
    </Link>
  }

  return (
    <div className="app-top-navigation flex min-w-0 flex-1 self-stretch items-center overflow-hidden max-[1200px]:order-3 max-[1200px]:basis-full">
      <nav ref={navigationRef} className={`top-navigation-links ${topNavStyles.nav} relative flex h-full min-w-0 items-center gap-1 overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden`} aria-label="主导航">
        <span ref={indicatorRef} className="top-navigation-indicator pointer-events-none absolute bottom-0 left-0 h-[2px] rounded-t-sm bg-[var(--app-accent)] opacity-0 [transition:transform_220ms_cubic-bezier(.2,.8,.2,1),width_220ms_cubic-bezier(.2,.8,.2,1),opacity_150ms_ease] motion-reduce:transition-none" aria-hidden="true" />
        {bugOnly ? navLink('/testing?tab=bugs', 'Bug列表', 'navBug', testingTab === 'bugs') : <>
          {navLink(projectsHref(), '迭代与需求', 'navSprint', inProjects)}
          <TopNavTabMenu label="测试" menuLabel="测试工作区" icon="testing"
            items={TESTING_TAB_OPTIONS}
            activeKey={testingTab && testingTab !== 'bugs' ? testingTab : null}
            hrefForItem={testingHref}
            open={openMenu === 'testing'}
            onOpenChange={nextOpen => handleMenuOpenChange('testing', nextOpen)} />
          {navLink(testingHref('bugs'), 'Bug列表', 'navBug', testingTab === 'bugs')}
          <TopNavTabMenu label="资产库" menuLabel="资产库" icon="assets"
            items={ASSET_LIBRARY_TABS}
            activeKey={assetTab}
            hrefForItem={assetHref}
            triggerHref={assetTriggerHref}
            open={openMenu === 'assets'}
            onOpenChange={nextOpen => handleMenuOpenChange('assets', nextOpen)} />
          <TopNavTabMenu label="基础服务" menuLabel="基础服务" icon="services"
            items={BASE_SERVICE_TABS}
            activeKey={baseServiceTab}
            hrefForItem={baseServicesHref}
            open={openMenu === 'services'}
            onOpenChange={nextOpen => handleMenuOpenChange('services', nextOpen)} />
        </>}
      </nav>
    </div>
  )
}
