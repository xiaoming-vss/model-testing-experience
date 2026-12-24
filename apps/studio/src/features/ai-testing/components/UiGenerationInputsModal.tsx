import { useUiFunctionCases } from '../hooks/useUiFunctionCases'
import { UiFunctionCasePicker } from './UiFunctionCasePicker'
import { useExecutionConfig, type ExecutionConfigResult } from '../hooks/useExecutionConfig'
import { ExecutionConfigSection } from './ExecutionConfigSection'
import { Alert, Button, Input, Modal, Steps } from 'antd'
import { useEffect, useRef, useState } from 'react'
import { getErrorMessage } from '@/utils/format'
import type { UiGenerationRunInputs, UiSurfaceBrowserInput } from '../api/generationChain.api'
import { useUiGenerationSourceSelection } from '../hooks/useUiGenerationSourceSelection'
import { randomId } from '@/shared/utils/crypto'
import { UiGenerationSourceConfig, type UiGenerationSourceOptionsState } from './UiGenerationSourceConfig'
import taskStyles from '../styles/ai-task-detail.module.css'

const steps = [{ title: '选择源码' }, { title: '测试环境' }, { title: '核对并运行' }]

export function UiGenerationInputsModal({
  projectId, requirementId, sourceOptions, busy = false, onOpenProfile, onClose, onSubmit,
}: {
  projectId: string
  requirementId: string
  sourceOptions: UiGenerationSourceOptionsState
  busy?: boolean
  onOpenProfile?: () => void
  onClose: () => void
  onSubmit: (inputs: UiGenerationRunInputs & ExecutionConfigResult) => Promise<unknown>
}) {
  const scope = useUiFunctionCases(projectId, requirementId)
  const execConfig = useExecutionConfig({ projectId, enabled: true, gitlabMode: 'single' })
  const [step, setStep] = useState(0)
  const [browser, setBrowser] = useState<UiSurfaceBrowserInput>({ url: '', loginNote: '' })
  const browserRevision = useRef(randomId())
  const updateBrowser = (key: keyof UiSurfaceBrowserInput, value: string) => {
    browserRevision.current = randomId()
    setBrowser(current => ({ ...current, [key]: value }))
  }
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<unknown>()
  const submitting = useRef(false)
  const stepTop = useRef<HTMLDivElement>(null)
  const { selection, resolved, setRepositoryId, setCommitMode } = useUiGenerationSourceSelection(sourceOptions.data)
  const { profile, repository } = resolved
  const canContinueSource = !sourceOptions.loading && !sourceOptions.error && resolved.ready
  const canSubmit = scope.ready && !saving && !busy && canContinueSource
    && /^https?:\/\/\S+$/i.test(browser.url.trim()) && Boolean(browser.loginNote.trim())

  useEffect(() => { stepTop.current?.closest('.ant-modal-body')?.scrollTo?.(0, 0) }, [step])

  async function submit() {
    if (submitting.current || !canSubmit || !execConfig.ready || !profile || !repository) return
    submitting.current = true
    setSaving(true)
    setError(undefined)
    try {
      await onSubmit({
        ...execConfig.getResult(),
        functionCaseIds: scope.ids,
        browserRevision: browserRevision.current,
        uiSurfaceBrowser: { url: browser.url.trim(), loginNote: browser.loginNote.trim() },
        sourceProfileCandidateId: profile.candidateId,
        sourceRepositoryId: repository.repositoryId,
        sourceCommitMode: selection.commitMode,
      })
      onClose()
    } catch (reason) {
      if (getErrorMessage(reason) !== '已取消操作') setError(reason)
    } finally {
      setSaving(false)
      submitting.current = false
    }
  }

  function changeStep(next: number) {
    setError(undefined)
    setStep(next)
  }

  const footer = <div className="gc-ui-input-actions flex flex-wrap justify-end gap-2 border-t border-[var(--app-surface-divider)] pt-3">
    {step === 2 && !saving && <span className="mr-auto self-center text-xs text-[var(--app-surface-text-muted)]">
      {!canContinueSource ? '请重新确认源码。' : busy ? '正在运行中…' : execConfig.blockingReason}
    </span>}
    <Button onClick={onClose} disabled={saving}>取消</Button>
    {step > 0 ? <Button onClick={() => changeStep(step - 1)} disabled={saving}>上一步</Button> : null}
    {step === 0 ? <Button type="primary" disabled={!canContinueSource || busy} onClick={() => changeStep(1)}>下一步：测试环境</Button>
      : step === 1 ? <Button type="primary" disabled={!canSubmit} onClick={() => changeStep(2)}>核对并运行</Button>
        : <Button type="primary" disabled={!canSubmit || !execConfig.ready} loading={saving} onClick={() => void submit()}>
          开始生成
        </Button>}
  </div>

  return <Modal open centered destroyOnHidden title="配置 UI 测试生成"
    width={880} className="gc-ui-input-modal" rootClassName={taskStyles.scope} mask={{ closable: false }} closable={!saving}
    onCancel={() => { if (!saving) onClose() }} footer={footer}>
    <div ref={stepTop}><Steps className="gc-ui-input-steps m-0 mb-5" size="small" responsive={false} current={step} items={steps} /></div>
    {error ? <Alert showIcon type="error" title={getErrorMessage(error)} /> : null}
    {busy && !saving ? <Alert showIcon type="info" title="UI 测试正在运行，请等待本次运行结束。" /> : null}
    {step === 0 ? <UiGenerationSourceConfig requirementId={requirementId} optionsState={sourceOptions}
      selection={selection} resolved={resolved} disabled={saving || busy}
      onRepositoryChange={setRepositoryId} onCommitModeChange={setCommitMode}
      onOpenProfile={onOpenProfile ? () => { onClose(); onOpenProfile() } : undefined} /> : null}
    {step === 1 ? <fieldset disabled={saving || busy} className="m-0 mt-4 grid min-w-0 gap-3 border-0 p-0">
      <Alert showIcon type="info" title="根据所选正式功能用例从源码提取页面和元素，再尝试打开测试环境进行浏览器验证。" />
      <UiFunctionCasePicker scope={scope} />
      <label className="grid gap-1">测试环境 URL
        <Input value={browser.url} onChange={event => updateBrowser('url', event.target.value)} placeholder="https://test.example.com" />
      </label>
      <label className="grid gap-1">登录说明
        <Input.TextArea value={browser.loginNote} autoComplete="off" autoSize={{ minRows: 2, maxRows: 4 }}
          placeholder="例如：账号 test_user，密码 Test@1234；登录页还有验证码或租户号时也一并写在这里"
          onChange={event => updateBrowser('loginNote', event.target.value)} />
      </label>
      <p className="m-0 text-xs text-[var(--app-surface-text-muted)]">
        账号、密码和额外验证信息写在同一条说明里，采集时由模型按说明填写登录表单，不限于两个字段；内容随本次尝试加密保存，运行结束后清除。
      </p>
    </fieldset> : null}
    {step === 2 ? <div className="gc-ui-input-confirm gc-ui-input-step-panel mt-4 grid gap-4">
      <dl className="gc-ui-input-summary m-0 grid grid-cols-[110px_minmax(0,1fr)] overflow-hidden rounded-[8px] border border-[var(--app-surface-divider)] [&>*]:m-0 [&>*]:border-b [&>*]:border-[var(--app-surface-divider)] [&>*]:px-3 [&>*]:py-2.5 [&>:nth-last-child(-n+2)]:border-b-0 [&_dd]:min-w-0 [&_dd]:[overflow-wrap:anywhere] [&_dt]:bg-[var(--app-surface-hover)] [&_dt]:text-[var(--app-surface-text-muted)] max-[640.01px]:grid-cols-[82px_minmax(0,1fr)]">
        <dt>当前画像</dt><dd>{profile?.label ?? '未选择'}</dd>
        <dt>前端仓库</dt><dd>{repository?.pathWithNamespace ?? '未选择'}</dd>
        <dt>分支</dt><dd>{repository?.branch || '未记录'}</dd>
        <dt>Commit</dt><dd>{selection.commitMode === 'profile' ? repository?.commit || '未记录' : '启动时读取分支最新 HEAD'}</dd>
        <dt>采集依据</dt><dd>当前采用的材料整理 + 所选 {scope.ids.length} 条正式功能用例</dd>
        <dt>测试环境</dt><dd>{browser.url.trim()}</dd>
      </dl>
      <Alert showIcon type="info" title="将以本次输入生成一份候选，已有候选和当前内容会保留。" />
      <ExecutionConfigSection config={execConfig} withTopDivider showInstruction disabled={saving || busy} onNavigateAway={onClose} />
    </div> : null}
  </Modal>
}
