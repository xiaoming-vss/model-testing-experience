import { lazy, useEffect, type ReactNode } from 'react'
import { ThemeSelect } from '@/shared/components/ThemeSelect'
import { ClusterOutlined, CodeOutlined, LogoutOutlined, SettingOutlined, TeamOutlined, UserOutlined } from '@ant-design/icons'
import { Button, Dropdown, Layout, Popover, Spin, Tooltip } from 'antd'
import { Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { cx } from '@/shared/utils/cx'
import { useCurrentUser } from '@/domain/auth/hooks/useCurrentUser'
import { useLogout } from '@/features/auth/hooks/useLogout'
import { useActiveProject } from '@/domain/projects/hooks/useActiveProject'
import { AppNavigationBrand, AppSidebar } from './AppSidebar'
import { AppProjectOverlays } from './AppProjectOverlays'
import { ProjectSwitcher } from './ProjectSwitcher'
import { navigationIndex } from './navigation'
import { useNavigationTransition } from './useNavigationTransition'
import { useScopeTransition } from './useScopeTransition'
import { installTabMotion } from '@/shared/ui/tabMotion'
import { canNavigateAway } from '@/shared/utils/unsavedChanges'
import '@/shared/styles/tab-motion.css'
import { useWorkbenchStore } from '@/domain/projects/store/workbench.store'
import { normalizeProjectId } from '@/utils/format'
import { isBugOnlyProject, useProjectAccess } from '@/domain/projects/hooks/useProjectAccess'
import { ProjectRouteGuard } from '../router/guards/ProjectRouteGuard'
import { RouteSuspense } from '../router/RouteSuspense'

const AssetLibraryPage = lazy(() => import('../pages/AssetLibraryPage').then(({ AssetLibraryPage }) => ({ default: AssetLibraryPage })))
const RequirementDetailPage = lazy(() => import('../pages/RequirementDetailPage').then(({ RequirementDetailPage }) => ({ default: RequirementDetailPage })))
const ApiCollectionDetailPage = lazy(() => import('@/features/api-automation/pages/ApiCollectionDetailPage').then(({ ApiCollectionDetailPage }) => ({ default: ApiCollectionDetailPage })))
const ChangePasswordPage = lazy(() => import('@/features/auth/pages/ChangePasswordPage').then(({ ChangePasswordPage }) => ({ default: ChangePasswordPage })))
const LdapSettingsPage = lazy(() => import('@/features/admin/pages/LdapSettingsPage').then(({ LdapSettingsPage }) => ({ default: LdapSettingsPage })))
const RuntimePage = lazy(() => import('@/features/admin/pages/RuntimePage'))
const adminRoutes: Record<string, string> = { 'admin-users': '/admin/users', 'admin-ldap': '/admin/ldap', 'admin-runtime': '/admin/runtime' }
const AccountManagementPage = lazy(() => import('@/features/admin/pages/AccountManagementPage').then(({ AccountManagementPage }) => ({ default: AccountManagementPage })))
const AgentHubPage = lazy(() => import('@/features/agent-hub/pages/AgentHubPage').then(({ AgentHubPage }) => ({ default: AgentHubPage })))
const ProfilePage = lazy(() => import('@/features/profile/pages/ProfilePage').then(({ ProfilePage }) => ({ default: ProfilePage })))
const ProjectsPage = lazy(() => import('@/app/pages/ProjectsPage').then(({ ProjectsPage }) => ({ default: ProjectsPage })))
const SprintDetailPage = lazy(() => import('@/features/projects/pages/SprintDetailPage').then(({ SprintDetailPage }) => ({ default: SprintDetailPage })))
const AiSkillLibraryPage = lazy(() => import('@/features/ai-testing/pages/AiSkillLibraryPage').then(({ AiSkillLibraryPage }) => ({ default: AiSkillLibraryPage })))
const BaseServicesPage = lazy(() => import('@/app/pages/BaseServicesPage').then(({ BaseServicesPage }) => ({ default: BaseServicesPage })))
const TestingPage = lazy(() => import('../pages/TestingPage').then(({ TestingPage }) => ({ default: TestingPage })))
const InterfaceDetailPage = lazy(() => import('@/features/interface-library/pages/InterfaceDetailPage').then(({ InterfaceDetailPage }) => ({ default: InterfaceDetailPage })))
const TestOrderWorkspacePage = lazy(() => import('@/features/test-orders/pages/TestOrderWorkspacePage').then(({ TestOrderWorkspacePage }) => ({ default: TestOrderWorkspacePage })))
const BugDetailPage = lazy(() => import('@/features/bugs/pages/BugDetailPage').then(({ BugDetailPage }) => ({ default: BugDetailPage })))
const BugSubmitPage = lazy(() => import('@/features/bugs/pages/BugSubmitPage').then(({ BugSubmitPage }) => ({ default: BugSubmitPage })))
const UiTestSuiteCasePage = lazy(() => import('@/features/ui-automation/pages/UiTestSuiteCasePage').then(({ UiTestSuiteCasePage }) => ({ default: UiTestSuiteCasePage })))
const PerformanceSuiteDetailPage = lazy(() => import('@/features/performance/pages/PerformanceSuiteDetailPage').then(({ PerformanceSuiteDetailPage }) => ({ default: PerformanceSuiteDetailPage })))

const { Header, Content } = Layout

function usePasswordRedirect() {
  const navigate = useNavigate()
  useEffect(() => {
    const redirect = () => navigate('/change-password', { replace: true })
    window.addEventListener('password-change-required', redirect)
    return () => window.removeEventListener('password-change-required', redirect)
  }, [navigate])
}

function AgentHubHeaderButton({ active, onOpen }: { active: boolean; onOpen: () => void }) {
  return (
    <Tooltip title="Agent 接入中心">
      <button
        type="button"
        aria-label="Agent 接入中心"
        aria-current={active ? 'page' : undefined}
        className={cx(
          'inline-flex h-8 shrink-0 cursor-pointer items-center gap-1.5 rounded-[8px] border px-2.5 text-[12.5px] font-medium whitespace-nowrap transition-colors',
          active
            ? 'border-[var(--app-accent-border)] bg-[var(--app-accent-surface)] font-semibold text-[var(--app-accent)]'
            : 'border-[var(--button-border)] bg-[var(--button-bg)] text-[var(--button-text)] hover:border-[var(--button-hover-border)] hover:bg-[var(--button-hover-bg)]',
        )}
        onClick={onOpen}
      >
        <CodeOutlined aria-hidden="true" />
        <span className="max-[640px]:hidden">Agent 接入</span>
      </button>
    </Tooltip>
  )
}

export function AppShell({ children }: { children?: ReactNode }) {
  const location = useLocation()
  const navigate = useNavigate()
  const logout = useLogout()
  const { token, userQuery } = useCurrentUser()
  const currentUser = userQuery.data
  const mustChangePassword = Boolean(currentUser?.mustChangePassword)
  const isSuperAdmin = Boolean(currentUser?.isSuperAdmin)
  const { activeProjectId, projects, projectsQuery, setActiveProjectId } = useActiveProject()
  const access = useProjectAccess(activeProjectId)
  const bugOnly = isBugOnlyProject(access.project)
  const contentRef = useNavigationTransition(
    navigationIndex(location.pathname, location.search, bugOnly),
    location.pathname,
  )
  const prepareScopeTransition = useScopeTransition(contentRef, activeProjectId)
  const showWorkbenchHeader = !['/agent-hub', '/profile', '/change-password', '/admin/'].some((path) => location.pathname.startsWith(path))
  const isAgentHub = location.pathname.startsWith('/agent-hub')

  const shellClassName = `app-shell app-shell-macos${location.pathname.startsWith('/base-services') ? ' app-shell-base-services' : ''}${location.pathname.startsWith('/requirements/') ? ' app-shell-requirement-detail' : ''}`

  useEffect(() => installTabMotion(document.body), [])

  usePasswordRedirect()

  if (!token) {
    return <Navigate to="/login" replace state={{ from: location }} />
  }
  if (mustChangePassword && location.pathname !== '/change-password') {
    return <Navigate to="/change-password" replace />
  }

  return (
    <Layout className={shellClassName}>
      <Layout>
        <Header className="app-header compact-header justify-end">
          <AppNavigationBrand bugOnly={bugOnly} />
          {showWorkbenchHeader ? (
            <>
              <span aria-hidden="true" className="select-none text-base leading-none font-light text-[var(--app-shell-border)]">/</span>
              <div className="app-header-main min-w-0">
                <ProjectSwitcher
                  projects={projects}
                  activeProjectId={activeProjectId}
                  activeProject={access.project}
                  loading={projectsQuery.isLoading}
                  canReadActive={access.can('read')}
                  canManageActive={access.can('manage')}
                  bugOnly={bugOnly}
                  onSelectProject={(id) => {
                    if (id === activeProjectId || !canNavigateAway()) return
                    prepareScopeTransition(activeProjectId, id, projects.map(normalizeProjectId))
                    setActiveProjectId(id)
                    if (location.pathname.startsWith('/requirements/')) navigate('/projects')
                  }}
                  onOpenMembers={(id) => useWorkbenchStore.getState().openProjectPanel('members', id)}
                  onOpenSettings={(id) => useWorkbenchStore.getState().openProjectPanel('settings', id)}
                  onCreateProject={() => { if (canNavigateAway()) useWorkbenchStore.getState().openProjectModal() }}
                />
              </div>
              <span aria-hidden="true" className="mx-1 h-4 w-px shrink-0 bg-[var(--app-shell-divider)] max-[1200px]:hidden" />
            </>
          ) : null}
          <AppSidebar bugOnly={bugOnly} />
          <div className="app-header-actions flex shrink-0 items-center gap-1.5 max-[1200px]:ml-auto">
            <Popover trigger="click" placement="bottomRight" content={
              <div className="app-feedback-content max-w-[280px] text-[var(--app-shell-text)]">需求、想法和问题，请联系 <a href="mailto:limingjiang.x@gmail.com">limingjiang.x@gmail.com</a></div>
            }>
              <Button type="text" className="app-feedback-trigger text-xs whitespace-nowrap text-[var(--app-accent)]" aria-label="测试阶段反馈联系方式">测试阶段</Button>
            </Popover>
            <AgentHubHeaderButton active={isAgentHub} onOpen={() => { if (canNavigateAway()) navigate('/agent-hub') }} />
            <ThemeSelect />
            <Dropdown
              menu={{
                items: [
                  ...(isSuperAdmin
                    ? [{ key: 'admin-users', icon: <TeamOutlined />, label: '账号管理' }, { key: 'admin-ldap', icon: <SettingOutlined />, label: 'LDAP 认证' }, { key: 'admin-runtime', icon: <ClusterOutlined />, label: '运行中心' }, { type: 'divider' as const }]
                    : []),
                  { key: 'profile', icon: <SettingOutlined />, label: '个人设置' },
                  { type: 'divider' },
                  {
                    key: 'logout',
                    icon: <LogoutOutlined />,
                    label: '退出登录',
                    danger: true,
                  },
                ],
                onClick: ({ key }) => {
                  if (['profile', ...Object.keys(adminRoutes), 'logout'].includes(key) && !canNavigateAway()) return
                  if (key === 'profile') navigate('/profile')
                  if (adminRoutes[key]) navigate(adminRoutes[key])
                  if (key === 'logout') {
                    if (!logout.isPending) {
                      logout.mutate(undefined, {
                        onSuccess: () => navigate('/login', { replace: true }),
                      })
                    }
                  }
                },
              }}
              trigger={['click']}
            >
              <Tooltip title="当前用户">
                <Button type="text" shape="circle" icon={<UserOutlined />} />
              </Tooltip>
            </Dropdown>
          </div>
        </Header>
        <Content ref={contentRef} className="app-content">
          {projectsQuery.isPending || (projects.length > 0 && !activeProjectId) ? <Spin aria-label="项目加载中" /> : <ProjectRouteGuard>
          <RouteSuspense>
          {children ?? <Routes>
            <Route path="/projects" element={<ProjectsPage />} />
            <Route path="/projects/:projectId/sprints/:sprintId" element={<SprintDetailPage />} />
            <Route path="/testing" element={<TestingPage />} />
            <Route path="/asset-library" element={<AssetLibraryPage />} />
            <Route path="/asset-library/interfaces/new" element={<InterfaceDetailPage />} />
            <Route path="/asset-library/interfaces/:interfaceId" element={<InterfaceDetailPage />} />
            <Route path="/test-cases" element={<Navigate to="/asset-library?tab=cases" replace />} />
            <Route path="/test-orders/:orderId" element={<TestOrderWorkspacePage />} />
            <Route path="/requirements/:requirementId" element={<RequirementDetailPage />} />
            <Route path="/bugs/new" element={<BugSubmitPage />} />
            <Route path="/bugs/:bugId" element={<BugDetailPage />} />
            <Route path="/ai-testing/skills" element={<Navigate to="/base-services?tab=skills" replace />} />
            <Route path="/base-services" element={<BaseServicesPage skillLibrary={<AiSkillLibraryPage embedded />} />} />
            <Route path="/api-automation/collections/:collectionId" element={<ApiCollectionDetailPage />} />
            <Route path="/ui-automation/suites/:suiteId" element={<UiTestSuiteCasePage />} />
            <Route path="/performance/suites/:suiteId" element={<PerformanceSuiteDetailPage />} />
            <Route path="/agent-hub/*" element={<AgentHubPage key={currentUser?.userId} projects={projects} userName={currentUser?.name} />} />
            <Route path="/profile" element={<ProfilePage />} />
            <Route path="/change-password" element={<ChangePasswordPage />} />
            <Route path="/admin/ldap" element={<LdapSettingsPage />} />
            <Route path="/admin/runtime" element={<RuntimePage adminId={isSuperAdmin ? currentUser?.userId : undefined} />} />
            <Route path="/admin/users" element={<AccountManagementPage />} />
            <Route path="*" element={<Navigate to="/projects" replace />} />
          </Routes>}
          </RouteSuspense>
          </ProjectRouteGuard>}
        </Content>
        {showWorkbenchHeader ? (
          <AppProjectOverlays
            projects={projects}
            activeProjectId={activeProjectId}
            activeCanRead={access.can('read')}
            activeCanManage={access.can('manage')}
          />
        ) : null}
      </Layout>
    </Layout>
  )
}
