import { useQuery } from '@tanstack/react-query'
import { Alert, Button, Checkbox, Input, Modal, Radio, Select, Switch } from 'antd'
import { useRef, useState } from 'react'
import { api, listItems } from '@/services/api'
import { randomId } from '@/shared/utils/crypto'
import { getErrorMessage } from '@/utils/format'
import { generationCandidatesApi } from '../api/generationCandidates.api'
import type { UiRecordedCasesArtifact, UiRecordedWriteMode } from '../api/uiRecorded.contract'
import { useExecutionConfig } from '../hooks/useExecutionConfig'
import { useUiFunctionCases } from '../hooks/useUiFunctionCases'
import { isFrontendRepository } from '../utils/uiGenerationSource'
import { ExecutionConfigSection } from './ExecutionConfigSection'
import { UiFunctionCasePicker } from './UiFunctionCasePicker'
import type { UiGenerationSourceOptionsState } from './UiGenerationSourceConfig'
import taskStyles from '../styles/ai-task-detail.module.css'

export type UiRecordedRetry = {
  candidateId: string
  expectedCandidateToken: string
  artifact: UiRecordedCasesArtifact
  ids: string[]
}

export function UiRecordedGenerationModal({ projectId, requirementId, sourceOptions, retry, busy, onClose, onStarted }: {
  projectId: string
  requirementId: string
  sourceOptions?: UiGenerationSourceOptionsState
  retry?: UiRecordedRetry
  busy?: boolean
  onClose: () => void
  onStarted: (attemptId: string) => void
}) {
  const scope = useUiFunctionCases(projectId, requirementId, !retry)
  const environments = useQuery({
    queryKey: ['testEnvironments', projectId, 'ui'],
    queryFn: () => api.getApiEnvironments(projectId, 'ui'),
  })
  const options = listItems(environments.data).filter(item => item.kind === 'ui' && item.environmentId)
  const [envId, setEnvId] = useState(retry?.artifact.environmentId)
  const environment = envId ? options.find(item => item.environmentId === envId)
    : options.find(item => item.isDefault) ?? (options.length === 1 ? options[0] : undefined)
  const [writeMode, setWriteMode] = useState<UiRecordedWriteMode>(retry?.artifact.writeMode ?? 'read_only')
  const [confirmedEnv, setConfirmedEnv] = useState<string>()
  const [source, setSource] = useState(true)
  const [repoId, setRepoId] = useState<string>()
  const profile = sourceOptions?.data?.currentProfile
  const repos = profile?.repositories.filter(item => isFrontendRepository(item) && item.available && item.commit && !item.profileError) ?? []
  const defaultId = sourceOptions?.data?.defaultRepositoryId ?? profile?.defaultRepositoryId
  const repo = repos.find(item => item.repositoryId === (repoId ?? defaultId)) ?? repos[0]
  const withSource = retry ? Boolean(retry.artifact.sourceRepository) : source && Boolean(repo)
  const config = useExecutionConfig({ projectId, enabled: true, gitlabMode: withSource ? 'single' : 'none' })
  const [instruction, setInstruction] = useState('')
  const [note, setNote] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<unknown>()
  const pending = useRef<{ key: string; id: string }>(undefined)
  const submitting = useRef(false)
  const retryCases = retry?.artifact.cases.filter(item => retry.ids.includes(item.functionCaseId))
  const writePattern = /新建|创建|编辑|修改|删除|保存|提交/
  const needsWrite = retryCases ? retryCases.some(item => writePattern.test(item.functionCaseTitle + item.stepMapping.map(step => step.sourceAction).join(' ')))
    : scope.selected.some(item => writePattern.test([item.title, item.steps, ...item.content?.steps.map(step => step.action) ?? []].join(' ')))
  const enabled = !busy && !saving && config.ready && (retry ? retry.ids.length > 0 : scope.ready)
    && !environments.error && environment?.environmentId && (writeMode === 'read_only' || confirmedEnv === environment.environmentId)

  async function submit() {
    if (!enabled || submitting.current || !environment?.environmentId) return
    submitting.current = true
    setSaving(true)
    setError(undefined)
    try {
      const execution = { gitlabConnectionId: '', ...config.getResult(), environmentId: environment.environmentId,
        functionCaseIds: retry?.ids ?? scope.ids, writeMode, instruction: instruction.trim() }
      const binding = { sourceProfileCandidateId: withSource ? profile?.candidateId : null,
        sourceRepositoryId: withSource ? repo?.repositoryId : null, sourceCommitMode: 'profile' as const }
      const key = JSON.stringify([execution, binding])
      if (pending.current?.key !== key) pending.current = { key, id: randomId() }
      const body = { ...execution, requestId: pending.current.id, ephemeralLoginNote: note.trim() || null }
      const result = retry
        ? await generationCandidatesApi.retryRecordedUiCases(requirementId, retry.candidateId, { ...body, expectedCandidateToken: retry.expectedCandidateToken })
        : await generationCandidatesApi.runRecordedUi(requirementId, { ...body, ...binding })
      onStarted(result.attemptId)
      onClose()
    } catch (reason) {
      setError(reason)
    } finally {
      submitting.current = false
      setSaving(false)
    }
  }

  return <Modal open centered width={760} className="gc-ui-input-modal" rootClassName={taskStyles.scope}
    title={retry ? '重试录制用例' : '录制式单用例生成（试点）'} mask={{ closable: false }} closable={!saving}
    onCancel={() => { if (!saving) onClose() }} onOk={() => void submit()} okText={retry ? '开始重试' : '开始录制'}
    cancelText="取消" confirmLoading={saving} cancelButtonProps={{ disabled: saving }} okButtonProps={{ disabled: !enabled }}>
    <div className="grid min-w-0 gap-4" inert={saving}>
      {retryCases ? <div>
        重试 {retryCases.length} 条，保留其余已通过的结果。
        <div className="max-h-24 overflow-auto">
          {retryCases.map(item => <div key={item.functionCaseId} className="break-all border-b border-[var(--app-list-row-border)] py-1">
            {item.functionCaseTitle}
            {item.blockingReason && <div className="text-xs text-[var(--app-surface-text-muted)]">{item.blockingReason}</div>}
          </div>)}
        </div>
      </div> : <UiFunctionCasePicker scope={scope} />}
      <label className="flex min-w-0 flex-col gap-1">
        <strong>探索提示（选填）</strong>
        <Input.TextArea aria-label="探索提示（选填）" autoSize={{ minRows: 2, maxRows: 4 }} maxLength={1000}
          placeholder="可补充菜单入口、前置筛选或测试数据说明，例如：目标在“任务中心 → 视频采集”，不在“真机采集”"
          value={instruction} onChange={event => setInstruction(event.target.value)} />
      </label>
      <div className="grid min-w-0 gap-1">
        <strong>UI 测试环境</strong>
        <Select aria-label="UI 测试环境" placeholder="选择测试环境" loading={environments.isPending}
          options={options.map(item => ({ value: item.environmentId, label: item.name }))}
          value={environment?.environmentId} onChange={id => { setEnvId(id); setConfirmedEnv(undefined) }} />
        {environments.error ? <Alert type="error" title={getErrorMessage(environments.error)}
          action={<Button onClick={() => void environments.refetch()}>重新读取环境</Button>} />
          : environments.isSuccess && !options.length ? <Alert type="warning" title="请先为项目配置 UI 测试环境。" /> : null}
        {environment && <span className="break-all text-xs text-[var(--app-surface-text-muted)]">{environment.baseUrl} · 探索和独立回放使用该环境配置的变量。</span>}
      </div>
      <Radio.Group value={writeMode} onChange={event => { setWriteMode(event.target.value); setConfirmedEnv(undefined) }}
        options={[{ label: '只读安全模式', value: 'read_only' }, { label: '允许测试环境写操作', value: 'allow_write' }]} />
      {writeMode === 'allow_write' ? <Checkbox disabled={!environment} checked={Boolean(confirmedEnv && confirmedEnv === environment?.environmentId)}
        onChange={event => setConfirmedEnv(event.target.checked ? environment?.environmentId : undefined)}>
        我确认该测试环境允许探索和独立回放创建、修改或提交数据。批量删除、支付等高危操作仍会被拦截。
      </Checkbox> : needsWrite && <Alert type="info" showIcon title="所选用例涉及写操作。若测试环境可写，建议选择「允许测试环境写操作」，否则相关步骤可能被阻塞。" />}
      {retry ? <span>沿用来源 · {retry.artifact.sourceRepository?.pathWithNamespace ?? '纯浏览器'}</span>
        : <div className="grid min-w-0 gap-2 border-t border-[var(--app-surface-divider)] pt-3">
          <div><Switch aria-label="参考仓库源码" disabled={!repo} checked={withSource} onChange={setSource} /> 参考仓库源码
            {!withSource && ' · 纯浏览器模式，无需 GitLab 授权'}</div>
          {withSource && <Select aria-label="前端仓库" value={repo.repositoryId} onChange={setRepoId}
            options={repos.map(item => ({ value: item.repositoryId, label: item.pathWithNamespace + ' · ' + item.branch + ' · ' + item.commit }))} />}
        </div>}
      <details><summary className="cursor-pointer">临时登录说明（选填）</summary>
        <Input.TextArea aria-label="临时登录说明" autoComplete="off" placeholder="环境变量不足时填写，运行结束后清除"
          value={note} onChange={event => { pending.current = undefined; setNote(event.target.value) }} />
      </details>
      <ExecutionConfigSection config={config} showInstruction={false} withTopDivider onNavigateAway={onClose} />
      {error ? <Alert type="error" title={getErrorMessage(error)} /> : null}
    </div>
  </Modal>
}
