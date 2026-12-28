import { Button, Checkbox, Input, Radio, Select, Switch } from 'antd'
import { useState, type ReactNode } from 'react'
import type { UiRecordedCasesArtifact, UiRecordedWriteMode } from '../api/uiRecorded.contract'
import type { uiRecordingSource } from '../utils/uiGenerationSource'

export function RecordingField({ title, extra, children }: {
  title: string
  extra?: ReactNode
  children: ReactNode
}) {
  return (
    <div className="grid min-w-0 shrink-0 gap-1.5">
      <div className="flex items-center justify-between gap-2 text-app-surface-text">
        <strong className="shrink-0">{title}</strong>
        {extra}
      </div>
      {children}
    </div>
  )
}

export function RetryCaseList({ retryCases }: { retryCases: UiRecordedCasesArtifact['cases'] }) {
  return (
    <>
      <div className="flex shrink-0 items-center justify-between border-b border-[var(--app-surface-divider)] bg-[var(--app-list-toolbar-bg)]/60 px-4 py-3 text-xs">
        <strong className="text-[var(--app-surface-text)]">待重试用例 ({retryCases.length})</strong>
        <span className="text-[var(--app-surface-text-muted)]">保留其余已通过的结果</span>
      </div>
      <div className="min-h-0 flex-1 space-y-2 overflow-auto p-3 text-xs">
        {retryCases.map(item => (
          <div
            key={item.functionCaseId}
            className="space-y-1 rounded-[8px] border border-[var(--app-surface-border)] bg-[var(--app-surface-raised)] px-3 py-2.5"
          >
            <div className="break-all font-medium leading-snug text-[var(--app-surface-text)]">
              {item.functionCaseTitle}
            </div>
            {item.blockingReason ? (
              <div className="text-[11.5px] leading-relaxed text-[var(--ant-color-warning)]">
                {item.blockingReason}
              </div>
            ) : null}
          </div>
        ))}
      </div>
    </>
  )
}

export function RecordingPermissions({
  environmentId, needsWrite, writeMode, onModeChange, confirmedEnv, setConfirmedEnv,
}: {
  environmentId?: string
  needsWrite: boolean
  writeMode: UiRecordedWriteMode
  onModeChange: (mode: UiRecordedWriteMode) => void
  confirmedEnv?: string
  setConfirmedEnv: (id?: string) => void
}) {
  return (
    <RecordingField title="环境操作权限">
      <Radio.Group
        value={writeMode}
        onChange={event => onModeChange(event.target.value)}
        className="grid w-full grid-cols-2 gap-2.5"
      >
        {([
          ['read_only', '只读安全模式', '仅浏览与断言，拦截写入'],
          ['allow_write', '允许测试环境写操作', '允许新建编辑，高危拦截'],
        ] as const).map(([mode, label, description]) => (
          <Radio
            key={mode}
            value={mode}
            aria-label={label}
            aria-description={description}
            className={`m-0 flex items-start rounded-[8px] border px-3 py-2.5 text-xs transition-colors ${
              writeMode === mode
                ? 'border-[var(--app-accent-border)] bg-[var(--app-accent-surface)]'
                : 'border-[var(--app-surface-border)] bg-[var(--app-surface)] hover:border-[var(--app-surface-text-muted)]'
            }`}
          >
            <span className="font-semibold">{label}</span>
            <span aria-hidden className="mt-1 block text-[11px] leading-snug text-app-surface-text-muted">
              {description}
            </span>
          </Radio>
        ))}
      </Radio.Group>
      {writeMode === 'allow_write' ? (
        <div className="rounded-[8px] border border-[var(--app-accent-border)] bg-[var(--app-accent-surface)]/55 px-3 py-2">
          <Checkbox
            disabled={!environmentId}
            checked={Boolean(confirmedEnv && confirmedEnv === environmentId)}
            onChange={event =>
              setConfirmedEnv(event.target.checked ? environmentId : undefined)
            }
          >
            <span className="text-[11.5px] leading-relaxed text-[var(--app-surface-text)]">
              我确认该测试环境允许探索和独立回放创建、修改或提交数据。批量删除、支付等高危操作仍会被拦截。
            </span>
          </Checkbox>
        </div>
      ) : needsWrite ? (
        <div className="flex items-center justify-between gap-2.5 rounded-[8px] border border-[color-mix(in_srgb,var(--ant-color-warning)_36%,transparent)] bg-[color-mix(in_srgb,var(--ant-color-warning)_12%,transparent)] px-3 py-2 text-[11.5px]">
          <span className="leading-snug text-[var(--ant-color-warning)]">
            所选用例涉及写操作，只读模式可能阻塞相关步骤。
          </span>
          {environmentId ? (
            <Button
              size="small"
              className="shrink-0 whitespace-nowrap"
              onClick={() => onModeChange('allow_write')}
            >
              一键允许写操作
            </Button>
          ) : null}
        </div>
      ) : null}
    </RecordingField>
  )
}

export function ExplorationHints({ instruction, setInstruction }: {
  instruction: string
  setInstruction: (text: string) => void
}) {
  function appendHint(text: string) {
    setInstruction(instruction.trim() ? `${instruction.trim()}\n${text}` : text)
  }

  return (
    <RecordingField
      title="探索提示（选填）"
      extra={
        <div className="flex items-center gap-1.5 text-[11px]">
          <button
            type="button"
            onClick={() => appendHint('入口路径：')}
            className="cursor-pointer border-0 bg-transparent p-0 text-[var(--app-accent)] hover:underline"
          >
            + 入口路径
          </button>
          <span aria-hidden className="text-[var(--app-surface-border)]">
            ·
          </span>
          <button
            type="button"
            onClick={() => appendHint('测试数据：')}
            className="cursor-pointer border-0 bg-transparent p-0 text-[var(--app-accent)] hover:underline"
          >
            + 测试数据
          </button>
        </div>
      }
    >
      <Input.TextArea
        aria-label="探索提示（选填）"
        autoSize={{ minRows: 2, maxRows: 4 }}
        maxLength={1000}
        placeholder="可补充菜单入口、前置筛选或测试数据说明，例如：目标在“任务中心 → 视频采集”，不在“真机采集”"
        value={instruction}
        onChange={event => setInstruction(event.target.value)}
      />
    </RecordingField>
  )
}

export function AdvancedRecordingOptions({
  retrySource, source, withSource, setSource, setRepoId, note, onNoteChange,
}: {
  retrySource?: string
  source: ReturnType<typeof uiRecordingSource>
  withSource: boolean
  setSource: (enabled: boolean) => void
  setRepoId: (id: string) => void
  note: string
  onNoteChange: (text: string) => void
}) {
  const [advancedOpen, setAdvancedOpen] = useState(withSource)
  const { repository: repo, repositories: repos } = source
  return (
    <div className="shrink-0 overflow-hidden rounded-[8px] border border-app-surface-border bg-app-surface text-app-surface-text">
      <button
        type="button"
        aria-expanded={advancedOpen}
        onClick={() => setAdvancedOpen(prev => !prev)}
        className="flex w-full cursor-pointer items-center justify-between gap-2 border-0 bg-transparent px-3 py-2 text-left text-xs text-inherit transition-colors hover:bg-[var(--app-surface-hover)]"
      >
        <span className="font-medium">高级选项</span>
        <span className="truncate text-[11px] text-[var(--app-surface-text-muted)]">
          {withSource ? '参考源码' : '纯浏览器'} · {note.trim() ? '已填临时登录' : '无临时登录'}{' '}
          {advancedOpen ? '▴' : '▾'}
        </span>
      </button>
      {advancedOpen ? (
        <div className="grid min-w-0 gap-3 border-t border-[var(--app-surface-divider)] bg-[var(--app-list-toolbar-bg)]/45 p-3">
          {retrySource != null ? (
            <div className="text-[var(--app-surface-text-muted)]">
              沿用来源 ·{' '}
              <span className="text-[var(--app-surface-text)]">
                {retrySource}
              </span>
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-2">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <div className="font-medium">参考仓库源码</div>
                  {!withSource ? (
                    <div className="text-[11px] text-[var(--app-surface-text-muted)]">
                      纯浏览器模式，无需 GitLab 授权
                    </div>
                  ) : null}
                </div>
                <Switch
                  size="small"
                  aria-label="参考仓库源码"
                  disabled={!repo}
                  checked={withSource}
                  onChange={setSource}
                />
              </div>
              {withSource ? (
                <Select
                  aria-label="前端仓库"
                  value={repo.repositoryId}
                  onChange={setRepoId}
                  options={repos.map(item => ({
                    value: item.repositoryId,
                    label: `${item.pathWithNamespace} · ${item.branch} · ${item.commit}`,
                  }))}
                />
              ) : null}
            </div>
          )}

          <div className="grid min-w-0 gap-1.5 border-t border-[var(--app-surface-divider)] pt-2.5">
            <span className="font-medium">临时登录说明（选填）</span>
            <Input.TextArea
              aria-label="临时登录说明"
              autoComplete="off"
              autoSize={{ minRows: 2, maxRows: 3 }}
              placeholder="环境变量不足时填写，运行结束后清除"
              value={note}
              onChange={event => onNoteChange(event.target.value)}
            />
          </div>
        </div>
      ) : null}
    </div>
  )
}
