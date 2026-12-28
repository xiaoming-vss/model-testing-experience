import { useQuery } from '@tanstack/react-query'
import { Alert, Button, Modal, Select } from 'antd'
import { useRef, useState } from 'react'
import { api, listItems } from '@/services/api'
import { randomId } from '@/shared/utils/crypto'
import { getErrorMessage } from '@/utils/format'
import { generationCandidatesApi } from '../api/generationCandidates.api'
import type { UiRecordedCasesArtifact, UiRecordedWriteMode } from '../api/uiRecorded.contract'
import { useExecutionConfig } from '../hooks/useExecutionConfig'
import { useUiFunctionCases } from '../hooks/useUiFunctionCases'
import { uiRecordingSource } from '../utils/uiGenerationSource'
import { ExecutionConfigSection } from './ExecutionConfigSection'
import { UiFunctionCasePicker } from './UiFunctionCasePicker'
import type { UiGenerationSourceOptionsState } from '../hooks/useUiGenerationSourceOptions'
import taskStyles from '../styles/ai-task-detail.module.css'
import { needsWriteAccess } from '../utils/uiRecorded'
import {
  AdvancedRecordingOptions, ExplorationHints, RecordingField, RecordingPermissions, RetryCaseList,
} from './UiRecordedModalSections'

export type UiRecordedRetry = {
  candidateId: string
  expectedCandidateToken: string
  artifact: UiRecordedCasesArtifact
  ids: string[]
}

type RecordingModalProps = {
  projectId: string
  requirementId: string
  sourceOptions?: UiGenerationSourceOptionsState
  retry?: UiRecordedRetry
  busy?: boolean
  onClose: () => void
  onStarted: (attemptId: string) => void
}

function useRecordingForm({ projectId, requirementId, sourceOptions, retry, busy, onClose, onStarted }: RecordingModalProps) {
  const scope = useUiFunctionCases(projectId, requirementId, !retry)
  const environments = useQuery({
    queryKey: ['testEnvironments', projectId, 'ui'],
    queryFn: () => api.getApiEnvironments(projectId, 'ui'),
  })
  const options = listItems(environments.data).filter(item => item.kind === 'ui' && item.environmentId)
  const [envId, setEnvId] = useState(retry?.artifact.environmentId)
  const environment = envId
    ? options.find(item => item.environmentId === envId)
    : options.find(item => item.isDefault) ?? (options.length === 1 ? options[0] : undefined)
  const [writeMode, setWriteMode] = useState<UiRecordedWriteMode>(retry?.artifact.writeMode ?? 'read_only')
  const [confirmedEnv, setConfirmedEnv] = useState<string>()
  const [source, setSource] = useState(true)
  const [repoId, setRepoId] = useState<string>()
  const recordingSource = uiRecordingSource(sourceOptions?.data, repoId)
  const { profile, repository: repo } = recordingSource
  const withSource = retry ? Boolean(retry.artifact.sourceRepository) : source && Boolean(repo)
  const config = useExecutionConfig({ projectId, enabled: true, gitlabMode: withSource ? 'single' : 'none' })
  const [instruction, setInstruction] = useState('')
  const [note, setNote] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<unknown>()
  const pending = useRef<{ key: string; id: string }>(undefined)
  const submitting = useRef(false)
  const retryCases = retry?.artifact.cases.filter(item => retry.ids.includes(item.functionCaseId))
  const needsWrite = (retryCases ?? scope.selected).some(needsWriteAccess)
  const selectedCount = retry ? retry.ids.length : scope.ids.length
  const writeConfirmed = writeMode === 'read_only' || Boolean(environment?.environmentId && confirmedEnv === environment.environmentId)
  const enabled = Boolean(
    !busy &&
      !saving &&
      config.ready &&
      (retry ? retry.ids.length > 0 : scope.ready) &&
      !environments.error &&
      environment?.environmentId &&
      writeConfirmed,
  )

  const blockerReason = busy
    ? '当前已有录制任务正在运行'
    : !selectedCount
      ? '请至少选择 1 条功能用例'
      : environments.error
        ? '测试环境读取失败，请重试'
        : !environment?.environmentId
          ? '请先选择 UI 测试环境'
          : !writeConfirmed
            ? '请勾选确认测试环境允许写操作'
            : !config.ready
              ? '请先选择本次使用的模型与授权'
              : null

  async function submit() {
    if (!enabled || submitting.current || !environment?.environmentId) return
    submitting.current = true
    setSaving(true)
    setError(undefined)
    try {
      const execution = {
        gitlabConnectionId: '',
        ...config.getResult(),
        environmentId: environment.environmentId,
        functionCaseIds: retry?.ids ?? scope.ids,
        writeMode,
        instruction: instruction.trim(),
      }
      const binding = {
        sourceProfileCandidateId: withSource ? profile?.candidateId : null,
        sourceRepositoryId: withSource ? repo?.repositoryId : null,
        sourceCommitMode: 'profile' as const,
      }
      const key = JSON.stringify([execution, binding])
      if (pending.current?.key !== key) pending.current = { key, id: randomId() }
      const body = { ...execution, requestId: pending.current.id, ephemeralLoginNote: note.trim() || null }
      const result = retry
        ? await generationCandidatesApi.retryRecordedUiCases(requirementId, retry.candidateId, {
            ...body,
            expectedCandidateToken: retry.expectedCandidateToken,
          })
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


  function changeMode(mode: UiRecordedWriteMode) {
    setWriteMode(mode)
    setConfirmedEnv(undefined)
  }

  function changeEnvironment(id: string) {
    setEnvId(id)
    setConfirmedEnv(undefined)
  }

  function changeNote(text: string) {
    pending.current = undefined
    setNote(text)
  }

  return {
    scope, retryCases, config, saving, error, submit,
    footer: { selectedCount, blockerReason, enabled, environmentName: environment?.name, writeMode },
    environmentField: { environments, options, environment, changeEnvironment },
    permissions: {
      environmentId: environment?.environmentId, needsWrite, writeMode,
      onModeChange: changeMode, confirmedEnv, setConfirmedEnv,
    },
    hints: { instruction, setInstruction },
    advanced: {
      retrySource: retry ? retry.artifact.sourceRepository?.pathWithNamespace ?? '纯浏览器' : undefined,
      source: recordingSource, withSource, setSource, setRepoId, note, onNoteChange: changeNote,
    },
  }
}

type RecordingForm = ReturnType<typeof useRecordingForm>

function RecordingFooter({ form, onClose }: { form: RecordingForm; onClose: () => void }) {
  const { saving, submit, retryCases: retry } = form
  const { selectedCount, blockerReason, enabled, environmentName, writeMode } = form.footer
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 text-xs">
      <div role="status" className="flex min-w-0 flex-1 items-center gap-2">
        {blockerReason ? (
          <>
            <span className="h-2 w-2 shrink-0 rounded-full bg-[var(--ant-color-warning)]" />
            <span className="truncate text-[var(--ant-color-warning)]">{blockerReason}</span>
          </>
        ) : (
          <>
            <span className="h-2 w-2 shrink-0 rounded-full bg-[var(--ant-color-success)]" />
            <span className="truncate text-[var(--app-surface-text-muted)]">
              就绪 · 将{retry ? '重试' : '录制'}{' '}
              <b className="font-semibold text-[var(--app-surface-text)]">{selectedCount}</b> 条用例 · 环境{' '}
              <b className="font-mono text-app-surface-text">{environmentName}</b> ·{' '}
              {writeMode === 'allow_write' ? '允许写操作' : '只读安全'}
            </span>
          </>
        )}
      </div>
      <div className="flex shrink-0 items-center gap-2">
        <Button disabled={saving} onClick={() => { if (!saving) onClose() }}>
          取消
        </Button>
        <Button
          type="primary"
          loading={saving}
          disabled={!enabled}
          onClick={() => void submit()}
        >
          {retry ? '开始重试' : '开始录制'}
        </Button>
      </div>
    </div>
  )
}

function RecordingEnvironment({ environments, options, environment, changeEnvironment }: RecordingForm['environmentField']) {
  return (
    <RecordingField
      title="UI 测试环境"
      extra={environment?.baseUrl ? (
        <span
          title={environment.baseUrl}
          className="truncate font-mono text-[11px] text-[var(--app-surface-text-muted)]"
        >
          {environment.baseUrl}
        </span>
      ) : null}
    >
      <Select
        aria-label="UI 测试环境"
        placeholder="选择测试环境"
        loading={environments.isPending}
        options={options.map(item => ({ value: item.environmentId, label: item.name }))}
        value={environment?.environmentId}
        onChange={changeEnvironment}
      />
      {environments.error ? (
        <Alert
          type="error"
          title={getErrorMessage(environments.error)}
          action={<Button onClick={() => void environments.refetch()}>重新读取环境</Button>}
        />
      ) : environments.isSuccess && !options.length ? (
        <Alert type="warning" title="请先为项目配置 UI 测试环境。" />
      ) : null}
    </RecordingField>
  )
}

export function UiRecordedGenerationModal(props: RecordingModalProps) {
  const form = useRecordingForm(props)
  const { retry, onClose } = props
  const { saving, retryCases, scope, config, error } = form
  return (
    <Modal
      open
      centered
      width="min(1180px, calc(100vw - 64px))"
      className="gc-ui-input-modal"
      rootClassName={taskStyles.scope}
      title={retry ? '重试录制用例' : '录制式 UI 用例生成'}
      mask={{ closable: false }}
      closable={!saving}
      onCancel={() => {
        if (!saving) onClose()
      }}
      classNames={{
        container: 'flex max-h-[calc(100dvh-48px)] flex-col overflow-hidden border border-app-surface-border p-0',
        header: 'm-0 flex-none border-b border-[var(--app-surface-divider)] bg-[var(--app-list-toolbar-bg)] py-[13px] pr-12 pl-5',
        title: 'text-sm font-semibold leading-[22px]',
        body: 'flex min-h-0 flex-auto flex-col overflow-hidden p-0',
        footer: 'm-0 flex-none border-t border-[var(--app-surface-divider)] bg-[var(--app-list-toolbar-bg)] px-5 py-3',
      }}
      footer={<RecordingFooter form={form} onClose={onClose} />}
    >
      <div
        className="grid h-[min(82vh,780px)] min-h-0 grid-rows-2 md:grid-rows-1 min-w-0 grid-cols-1 divide-y divide-[var(--app-surface-divider)] overflow-hidden md:grid-cols-[minmax(0,1.25fr)_minmax(0,1fr)] md:divide-x md:divide-y-0"
        inert={saving}
      >
        <div className="flex min-h-0 min-w-0 flex-col overflow-hidden bg-[var(--app-surface)]">
          {retryCases ? <RetryCaseList retryCases={retryCases} /> : <UiFunctionCasePicker scope={scope} />}
        </div>
        <div className="flex min-h-0 min-w-0 flex-col gap-4 overflow-auto bg-[var(--app-list-toolbar-bg)]/35 p-4 text-xs">
          <RecordingEnvironment {...form.environmentField} />
          <RecordingPermissions {...form.permissions} />
          <ExecutionConfigSection
            config={config}
            showTitle={false}
            showInstruction={false}
            onNavigateAway={onClose}
          />
          <ExplorationHints {...form.hints} />
          <AdvancedRecordingOptions {...form.advanced} />
          {error ? <Alert type="error" title={getErrorMessage(error)} /> : null}
        </div>
      </div>
    </Modal>
  )
}
