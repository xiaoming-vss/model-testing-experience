import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { api, listItems } from '@/services/api'

export type GitlabAuthMode = 'none' | 'single' | 'by-instance'
export type ExecutionConfigResult = {
  connectionId: string
  instruction: string
  gitlabConnectionId?: string
  gitlabConnectionIds?: Record<string, string>
}
export type GitlabInstanceField = {
  instanceUrl: string
  normalizedUrl: string
  connections: Array<{ connectionId: string; name: string; baseUrl: string; status: string }>
  selectedId: string
  needsSelection: boolean
  missing: boolean
}
export type ExecutionConfigOptions = {
  projectId?: string
  enabled: boolean
  gitlabMode?: GitlabAuthMode
  gitlabInstances?: string[]
  gitlabInstancesLoading?: boolean
  gitlabInstancesError?: unknown
}

function normalizeInstanceUrl(value: string) {
  try {
    const url = new URL(value)
    if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password) return ''
    return `${url.origin}${url.pathname.replace(/\/+$/, '')}`
  } catch { return '' }
}

function resolveId(items: { connectionId: string }[], selected?: string) {
  if (items.length === 1) return items[0].connectionId
  return items.find(item => item.connectionId === selected)?.connectionId ?? ''
}

export function useExecutionConfig({
  projectId, enabled, gitlabMode = 'none', gitlabInstances = [],
  gitlabInstancesLoading, gitlabInstancesError,
}: ExecutionConfigOptions) {
  const [modelId, setSelectedModelId] = useState('')
  const [gitlabIds, setGitlabIds] = useState<Record<string, string>>({})
  const [instruction, setInstruction] = useState('')
  function reset() {
    setSelectedModelId('')
    setGitlabIds({})
    setInstruction('')
  }
  const [session, setSession] = useState({ projectId, enabled })
  if (session.projectId !== projectId || session.enabled !== enabled) {
    setSession({ projectId, enabled })
    reset()
  }

  const active = enabled && Boolean(projectId)
  const llmQuery = useQuery({
    queryKey: ['llmConnections', projectId, 'select'],
    queryFn: () => api.getLlmConnections(projectId!),
    enabled: active,
  })
  const activeModels = listItems(llmQuery.data).filter(item => item.status === 'active')
  const selectedModelId = resolveId(activeModels, modelId)
  const gitlabQuery = useQuery({
    queryKey: ['gitlabConnections', projectId, 'select'],
    queryFn: () => api.getGitlabConnections(projectId!),
    enabled: active && gitlabMode !== 'none',
  })
  const connections = listItems(gitlabQuery.data).filter(item => item.status === 'active')
  const byInstance = gitlabMode === 'by-instance'
  const instances = new Map<string, string>()
  if (byInstance) {
    for (const url of gitlabInstances) {
      const key = normalizeInstanceUrl(url)
      if (!instances.has(key)) instances.set(key, url)
    }
  }
  const gitlabConfigError = instances.has('') ? '关联软件仓库缺少 GitLab 实例信息，请重新选择代码仓库' : ''
  instances.delete('')
  function field(normalizedUrl: string, instanceUrl: string): GitlabInstanceField {
    const matches = normalizedUrl
      ? connections.filter(item => normalizeInstanceUrl(item.baseUrl) === normalizedUrl)
      : connections
    return {
      instanceUrl, normalizedUrl, connections: matches,
      selectedId: resolveId(matches, gitlabIds[normalizedUrl]),
      needsSelection: matches.length > 1,
      missing: gitlabQuery.isSuccess && !matches.length,
    }
  }
  const gitlabSingle = gitlabMode === 'single' ? field('', '') : undefined
  const gitlabInstanceFields = Array.from(instances, ([key, url]) => field(key, url))
  const fields = gitlabSingle ? [gitlabSingle] : gitlabInstanceFields
  function setGitlabSelection(normalizedUrl: string, id: string) {
    setGitlabIds(previous => ({ ...previous, [normalizedUrl]: id }))
  }

  function getBlockingReason() {
    if (!projectId) return '请先选择项目'
    if (!enabled || llmQuery.isPending) return '正在读取本人 LLM 授权…'
    if (llmQuery.isError) return '读取本人 LLM 授权失败'
    if (!activeModels.length) return '请先配置本人 LLM 授权'
    if (!selectedModelId) return '请选择本次使用的模型'
    if (gitlabMode === 'none') return ''
    if (byInstance && gitlabInstancesError) return '读取 GitLab 实例失败'
    if (byInstance && gitlabInstancesLoading) return '正在读取 GitLab 实例…'
    if (gitlabConfigError) return gitlabConfigError
    if (gitlabQuery.isPending) return '正在读取本人 GitLab 授权…'
    if (gitlabQuery.isError) return '读取本人 GitLab 授权失败'
    if (fields.some(item => item.missing)) return '请先配置本人 GitLab 授权'
    if (fields.some(item => !item.selectedId)) return '请选择 GitLab 授权'
    return ''
  }
  const blockingReason = getBlockingReason()
  function getResult(): ExecutionConfigResult {
    if (blockingReason) throw new Error(blockingReason)
    const result: ExecutionConfigResult = { connectionId: selectedModelId, instruction: instruction.trim() }
    if (gitlabSingle) result.gitlabConnectionId = gitlabSingle.selectedId
    if (byInstance) {
      // 仓库绑定使用原始 URL 作键，同一实例的不同写法共用一次选择。
      const ids = new Map(fields.map(item => [item.normalizedUrl, item.selectedId]))
      result.gitlabConnectionIds = Object.fromEntries(gitlabInstances.map(url => [url, ids.get(normalizeInstanceUrl(url))!]))
    }
    return result
  }
  return {
    llmQuery, activeModels, selectedModelId, setSelectedModelId,
    gitlabMode, gitlabQuery, gitlabSingle, gitlabInstanceFields, gitlabConfigError,
    gitlabInstancesError, gitlabInstancesLoading, setGitlabSelection,
    needsGitlabUi: gitlabMode !== 'none' && (gitlabQuery.isError || fields.some(item => item.missing || item.needsSelection)
      || (byInstance && Boolean(gitlabInstancesError || gitlabConfigError))),
    instruction, setInstruction, ready: !blockingReason, blockingReason, getResult, reset,
  }
}
