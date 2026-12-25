import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, useLocation } from 'react-router-dom'
import { afterEach, describe, expect, it } from 'vitest'
import { AppSidebar } from './AppSidebar'

afterEach(cleanup)

function LocationOutput() {
  const location = useLocation()
  return <output>{`${location.pathname}${location.search}`}</output>
}

describe('AppSidebar', () => {
  it('limits developer navigation to Bugs and restores navigation after switching roles', () => {
    const view = render(<MemoryRouter initialEntries={['/testing?tab=bugs']}><AppSidebar bugOnly /></MemoryRouter>)
    expect(screen.getByRole('link', { name: 'Bug列表' })).toHaveAttribute('aria-current', 'page')
    expect(screen.queryByRole('link', { name: '迭代与需求' })).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: '基础服务' })).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: '代码风险分析' })).not.toBeInTheDocument()
    view.rerender(<MemoryRouter initialEntries={['/testing?tab=bugs']}><AppSidebar /></MemoryRouter>)
    expect(screen.getByRole('link', { name: '迭代与需求' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '基础服务' })).toBeInTheDocument()
  })

  it('merges sprints and requirements into one top-level entry and preserves sprint scope', () => {
    render(<MemoryRouter initialEntries={['/projects?sprint=s1']}><AppSidebar /></MemoryRouter>)
    const link = screen.getByRole('link', { name: '迭代与需求' })
    expect(link).toHaveAttribute('aria-current', 'page')
    expect(link).toHaveAttribute('href', '/projects?sprint=s1')
    expect(screen.queryByRole('link', { name: '需求' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '项目总览' })).not.toBeInTheDocument()
    expect(link.parentElement).toHaveAttribute('aria-label', '主导航')
  })

  it('design operations live in requirement detail; 代码风险分析 has no standalone sidebar entry', () => {
    render(<MemoryRouter initialEntries={['/requirements/req']}><AppSidebar /></MemoryRouter>)
    expect(screen.queryByRole('button', { name: '测试设计' })).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: '迭代与需求' })).toHaveAttribute('aria-current', 'page')
    expect(screen.queryByRole('link', { name: '代码风险分析' })).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: '迭代与需求' })).toBeVisible()
  })

  it('keeps domain testing entries, direct performance, and Bugs accessible in top navigation', () => {
    render(<MemoryRouter initialEntries={['/testing?tab=api']}><AppSidebar /></MemoryRouter>)
    expect(screen.getByRole('link', { name: 'API测试' })).toHaveAttribute('aria-current', 'page')
    fireEvent.click(screen.getByRole('link', { name: 'Bug列表' }))
    expect(screen.getByRole('link', { name: 'Bug列表' })).toHaveAttribute('aria-current', 'page')
    expect(screen.getByRole('link', { name: 'API测试' })).not.toHaveAttribute('aria-current')
    expect(screen.getByRole('navigation', { name: '主导航' })).toHaveClass('top-navigation-links', '[scrollbar-width:none]', '[&::-webkit-scrollbar]:hidden')
  })

  it.each([
    ['/test-orders/12', '功能测试'],
    ['/asset-library?tab=cases', '功能测试'],
    ['/testing?tab=functional', '功能测试'],
    ['/api-automation/collections/12', 'API测试'],
    ['/asset-library/interfaces/12', 'API测试'],
    ['/ui-automation/suites/12', 'UI测试'],
    ['/ui-cases/ui-1', 'UI测试'],
    ['/asset-library?tab=elements', 'UI测试'],
    ['/testing?tab=perf', '性能测试'],
    ['/performance/suites/12', '性能测试'],
    ['/bugs/12', 'Bug列表'],
    ['/asset-library?tab=apps', '基础服务'],
    ['/asset-library?tab=test-data', '基础服务'],
    ['/base-services?tab=monitoring', '基础服务'],
  ])('selects the domain parent navigation for %s', (path, label) => {
    render(<MemoryRouter initialEntries={[path]}><AppSidebar /></MemoryRouter>)
    expect(screen.getByRole('link', { name: label })).toHaveAttribute('aria-current', 'page')
  })

  it('keeps Bugs scope and places services in the main navigation', () => {
    render(<MemoryRouter initialEntries={['/testing?tab=library&requirementId=42']}><AppSidebar /></MemoryRouter>)
    expect(screen.getByRole('link', { name: 'Bug列表' })).toHaveAttribute('href', '/testing?tab=bugs&requirementId=42')
    expect(screen.getByRole('link', { name: '性能测试' })).toHaveAttribute('href', '/testing?tab=perf&requirementId=42')
    expect(screen.getByRole('link', { name: '基础服务' }).parentElement).toHaveAttribute('aria-label', '主导航')
  })

  it('renders the 7 domain-aggregated top-level entries in order', () => {
    render(<MemoryRouter initialEntries={['/testing?tab=orders']}><AppSidebar /></MemoryRouter>)
    const nav = screen.getByRole('navigation', { name: '主导航' })
    const labels = Array.from(nav.querySelectorAll<HTMLElement>('.sidebar-link-label')).map(element => element.textContent)
    expect(labels).toEqual(['迭代与需求', '功能测试', 'API测试', 'UI测试', '性能测试', 'Bug列表', '基础服务'])
  })

  it('hides UI domain tabs until hovered and navigates between suite, case library, and elements', async () => {
    const user = userEvent.setup()
    render(<MemoryRouter initialEntries={['/testing?tab=ui']}><AppSidebar /><LocationOutput /></MemoryRouter>)
    const trigger = screen.getByRole('link', { name: 'UI测试' })
    expect(trigger).toHaveAttribute('aria-expanded', 'false')
    expect(trigger).toHaveAttribute('aria-current', 'page')
    expect(screen.queryByRole('link', { name: 'UI 用例库' })).not.toBeInTheDocument()

    await user.hover(trigger)
    expect(await screen.findByRole('link', { name: 'UI测试集' })).toHaveAttribute('aria-current', 'page')
    const popoverContainer = document.querySelector<HTMLElement>('.top-nav-menu-popover .ant-popover-container')
    expect(popoverContainer).not.toBeNull()
    expect(popoverContainer!.style.padding).toBe('8px')
    expect(screen.getByRole('link', { name: 'UI 用例库' })).toHaveAttribute('href', '/asset-library?tab=ui-cases')
    expect(screen.getByRole('link', { name: '元素库' })).toHaveAttribute('href', '/asset-library?tab=elements')
    await waitFor(() => expect(trigger).toHaveAttribute('aria-expanded', 'true'))

    await user.click(screen.getByRole('link', { name: 'UI 用例库' }))
    expect(screen.getByRole('status')).toHaveTextContent('/asset-library?tab=ui-cases')
    await waitFor(() => expect(trigger).toHaveAttribute('aria-expanded', 'false'))
  })

  it('preserves testing query scope when navigating inside a domain hover menu', async () => {
    const user = userEvent.setup()
    render(<MemoryRouter initialEntries={['/testing?requirementId=42']}><AppSidebar /><LocationOutput /></MemoryRouter>)
    await user.hover(screen.getByRole('link', { name: 'API测试' }))
    await user.click(await screen.findByRole('link', { name: 'API测试集' }))
    expect(screen.getByRole('status')).toHaveTextContent('/testing?requirementId=42&tab=api')
    await waitFor(() => expect(screen.getByRole('link', { name: 'API测试' })).toHaveAttribute('aria-expanded', 'false'))
  })

  it('opens domain tabs with the keyboard and supports arrows and Escape', async () => {
    const user = userEvent.setup()
    render(<MemoryRouter initialEntries={['/testing?tab=ui']}><AppSidebar /></MemoryRouter>)
    const trigger = screen.getByRole('link', { name: 'UI测试' })
    trigger.focus()
    await user.keyboard('{ArrowDown}')
    const uiSuiteLink = await screen.findByRole('link', { name: 'UI测试集' })
    await waitFor(() => expect(uiSuiteLink).toHaveFocus())
    await user.keyboard('{ArrowRight}')
    expect(screen.getByRole('link', { name: 'UI 用例库' })).toHaveFocus()
    await user.keyboard('{Escape}')
    expect(trigger).toHaveFocus()
    await waitFor(() => expect(trigger).toHaveAttribute('aria-expanded', 'false'))
  })

  it('keeps an open interface detail on the API测试 trigger and UI case detail on the UI测试 trigger', () => {
    render(<MemoryRouter initialEntries={['/asset-library/interfaces/12']}><AppSidebar /></MemoryRouter>)
    const apiTrigger = screen.getByRole('link', { name: 'API测试' })
    expect(apiTrigger).toHaveAttribute('href', '/asset-library/interfaces/12')
    expect(apiTrigger).toHaveAttribute('aria-current', 'page')

    cleanup()
    render(<MemoryRouter initialEntries={['/ui-cases/ui-9']}><AppSidebar /></MemoryRouter>)
    const uiTrigger = screen.getByRole('link', { name: 'UI测试' })
    expect(uiTrigger).toHaveAttribute('href', '/ui-cases/ui-9')
    expect(uiTrigger).toHaveAttribute('aria-current', 'page')
  })

  it('keeps only one top navigation submenu open at a time', async () => {
    const user = userEvent.setup()
    render(<MemoryRouter initialEntries={['/testing?tab=orders']}><AppSidebar /></MemoryRouter>)
    const functional = screen.getByRole('link', { name: '功能测试' })
    const services = screen.getByRole('link', { name: '基础服务' })

    await user.hover(functional)
    expect(await screen.findByRole('link', { name: '功能用例库' })).toBeInTheDocument()
    await user.hover(services)
    expect(await screen.findByRole('link', { name: 'Skill库' })).toBeInTheDocument()
    await waitFor(() => expect(functional).toHaveAttribute('aria-expanded', 'false'))
    expect(services).toHaveAttribute('aria-expanded', 'true')
  })

  it('groups shared assets and base services under 基础服务 and navigates between them', async () => {
    const user = userEvent.setup()
    render(<MemoryRouter initialEntries={['/base-services?tab=mcp']}><AppSidebar /><LocationOutput /></MemoryRouter>)
    const trigger = screen.getByRole('link', { name: '基础服务' })
    expect(trigger).toHaveAttribute('aria-expanded', 'false')
    expect(trigger).toHaveAttribute('aria-current', 'page')
    expect(screen.queryByRole('link', { name: '软件仓库' })).not.toBeInTheDocument()

    await user.hover(trigger)
    expect(await screen.findByRole('link', { name: '软件仓库' })).toHaveAttribute('href', '/asset-library?tab=repositories')
    expect(screen.getByRole('link', { name: '测试数据' })).toHaveAttribute('href', '/asset-library?tab=test-data')
    expect(screen.getByRole('link', { name: 'MCP' })).toHaveAttribute('aria-current', 'page')
    await user.click(screen.getByRole('link', { name: 'GitLab' }))
    expect(screen.getByRole('status')).toHaveTextContent('/base-services?tab=gitlab')
    await waitFor(() => expect(trigger).toHaveAttribute('aria-expanded', 'false'))
  })
})
