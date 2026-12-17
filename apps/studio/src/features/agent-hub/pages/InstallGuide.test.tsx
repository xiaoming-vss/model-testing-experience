import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { InstallGuide } from './InstallGuide'

function show(version: string) {
  const json = { platform: 'linux-amd64', version, installerSha256: 'a'.repeat(64), offlineSha256: 'b'.repeat(64) }
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json(json)))
  render(<QueryClientProvider client={new QueryClient()}><InstallGuide generation platform external review createSprint createRequirement /></QueryClientProvider>)
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

it('links to immutable same-site installer and offline archive', async () => {
  show('0.2.1')
  const root = window.location.origin + '/agent-dist/0.2.1/'
  expect(await screen.findByRole('link', { name: '下载安装器' })).toHaveAttribute('href', root + 'mtx-install')
  expect(screen.getByRole('link', { name: '下载完整离线包' })).toHaveAttribute('href', root + 'mtx-offline-linux-amd64.zip')
})

it('does not offer installation from a malformed version pointer', async () => {
  show('../../private')
  expect(await screen.findByText('当前站点尚无可用安装包')).toBeInTheDocument()
  expect(screen.queryByRole('link')).not.toBeInTheDocument()
})

it('keeps old installers free of unsupported flags and agents', async () => {
  show('0.2.1')
  await screen.findByText(/mtx auth login/)
  expect(screen.queryByRole('checkbox')).not.toBeInTheDocument()
  expect(screen.queryByText('ZCode')).not.toBeInTheDocument()
  expect(screen.getByText(/mtx skill install/)).not.toHaveTextContent('--name')
})

it('uses the workflow on 0.7.0 without offering ZCode', async () => {
  show('0.7.0')
  expect(await screen.findByText(/mtx skill install/)).toHaveTextContent('--agent codex --name mtx-workflow')
  expect(screen.queryByText('ZCode')).not.toBeInTheDocument()
})

it('offers ZCode and keeps self-check and external access opt-in', async () => {
  show('0.7.5')
  fireEvent.click(await screen.findByText('ZCode'))
  expect(screen.getByText(/mtx skill install/)).toHaveTextContent('--agent zcode --name mtx-workflow')
  const login = screen.getByText(/mtx auth login/)
  expect(login).not.toHaveTextContent(/--review|--external|--platform-ai/)
  fireEvent.click(screen.getByRole('checkbox', { name: '候选自检' }))
  expect(screen.getByText(/mtx auth login/)).toHaveTextContent('--review')
  expect(screen.getByText(/mtx auth login/)).not.toHaveTextContent('--external')
})

it('requests neither creation permission until separately selected on 0.8.0', async () => {
  show('0.8.0')
  const sprint = await screen.findByRole('checkbox', { name: '创建迭代' })
  const requirement = screen.getByRole('checkbox', { name: '创建需求' })
  expect(sprint).not.toBeChecked()
  expect(requirement).not.toBeChecked()
  expect(screen.getByText(/mtx auth login/)).not.toHaveTextContent('--create-')
  fireEvent.click(sprint)
  expect(screen.getByText(/mtx auth login/)).toHaveTextContent('--create-sprint')
  expect(screen.getByText(/mtx auth login/)).not.toHaveTextContent('--create-requirement')
  fireEvent.click(requirement)
  expect(screen.getByText(/mtx auth login/)).toHaveTextContent('--create-requirement')
})
