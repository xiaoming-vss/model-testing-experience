import { Alert, Button, Input, Select } from 'antd'
import type { ReactNode } from 'react'
import { useNavigate } from 'react-router-dom'
import type { useExecutionConfig } from '../hooks/useExecutionConfig'

export type ExecutionConfigSectionProps = {
  config: ReturnType<typeof useExecutionConfig>
  showTitle?: boolean
  showInstruction?: boolean
  instructionLabel?: string
  instructionPlaceholder?: string
  disabled?: boolean
  withTopDivider?: boolean
  onNavigateAway?: () => void
}

function ConfigField({ label, children }: { label: string; children: ReactNode }) {
  return <div className="grid min-w-0 gap-1">
    <span>{label}</span>
    {children}
  </div>
}

export function ExecutionConfigSection({
  config, showTitle = true, showInstruction = true, instructionLabel = '生成要求（选填）',
  instructionPlaceholder = '补充本次生成需要关注的内容', disabled, withTopDivider, onNavigateAway,
}: ExecutionConfigSectionProps) {
  const navigate = useNavigate()
  const { llmQuery, activeModels, gitlabSingle, gitlabInstanceFields, gitlabQuery } = config
  function missing(tab: 'llm' | 'gitlab', instance?: string) {
    const service = tab === 'llm' ? 'LLM' : 'GitLab'
    return <Alert showIcon type="warning"
      title={`${instance ? instance + ' ' : ''}暂无可用的本人 ${service} 授权，请先在基础服务中配置。`}
      action={<Button size="small" disabled={disabled} onClick={() => {
        onNavigateAway?.()
        navigate(`/base-services?tab=${tab}`)
      }}>去基础服务配置</Button>}
    />
  }
  function failure(service: string, retry: () => void) {
    return <Alert showIcon type="error" title={`读取本人 ${service} 授权失败`}
      action={<Button size="small" disabled={disabled} onClick={retry}>重试</Button>} />
  }
  function gitlabControls() {
    if (!config.needsGitlabUi) return null
    if (config.gitlabMode === 'by-instance') {
      if (config.gitlabInstancesError) return <Alert showIcon type="error" title="读取 GitLab 实例失败" />
      if (config.gitlabInstancesLoading) return null
      if (config.gitlabConfigError) return <Alert showIcon type="error" title={config.gitlabConfigError} />
    }
    if (gitlabQuery.isError) return failure('GitLab', () => void gitlabQuery.refetch())
    return (gitlabSingle ? [gitlabSingle] : gitlabInstanceFields).map(field => {
      if (field.missing) return <div key={field.normalizedUrl}>{missing('gitlab', field.instanceUrl)}</div>
      if (!field.needsSelection) return null
      const label = field.instanceUrl ? `GitLab 授权 · ${field.instanceUrl}` : 'GitLab 授权'
      return <ConfigField key={field.normalizedUrl} label={label}>
        <Select className="w-full" aria-label={label} placeholder="请选择 GitLab 授权" disabled={disabled}
          value={field.selectedId || undefined} onChange={id => config.setGitlabSelection(field.normalizedUrl, id)}
          options={field.connections.map(item => ({ value: item.connectionId, label: `${item.name} · ${item.baseUrl}` }))} />
      </ConfigField>
    })
  }
  return <section className={withTopDivider ? 'grid gap-3 border-t border-[var(--app-surface-divider)] pt-4' : 'grid gap-3'}>
    {showTitle && <strong>执行配置</strong>}
    <ConfigField label="使用的模型">
      {llmQuery.isError ? failure('LLM', () => void llmQuery.refetch())
        : llmQuery.isSuccess && !activeModels.length ? missing('llm')
        : <Select className="w-full" aria-label="本次使用的模型" placeholder="请选择本次使用的模型"
            loading={llmQuery.isPending} disabled={disabled || llmQuery.isPending}
            value={config.selectedModelId || undefined} onChange={config.setSelectedModelId}
            options={activeModels.map(item => ({
              value: item.connectionId, label: item.modelId ? `${item.name} · ${item.modelId}` : item.name,
            }))} />}
    </ConfigField>
    {gitlabControls()}
    {showInstruction && <ConfigField label={instructionLabel}>
      <Input.TextArea aria-label={instructionLabel} autoSize={{ minRows: 3, maxRows: 8 }}
        placeholder={instructionPlaceholder} disabled={disabled}
        value={config.instruction} onChange={event => config.setInstruction(event.target.value)} />
    </ConfigField>}
  </section>
}
