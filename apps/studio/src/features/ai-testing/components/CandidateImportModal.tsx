import { useRef } from 'react'
import { TestDataPickerButton } from '@/shared/components/files/TestDataPicker'
import { Alert, Button, Modal, Select } from 'antd'
import type { ApiMatchContext } from '../api/apiInterfaceMatch.api'
import { ApiMatchArtifactSource, ApiMatchCaseSourceList, ApiMatchOutputCoverage } from './ApiMatchArtifactSource'
import type { CandidateChainKind, CurrentImportPreview } from '../api/generationCandidates.contract'
import { FunctionImportSelectionTree, type FunctionImportSelection } from './FunctionImportSelectionTree'

const ROW_WRAP = 'flex flex-wrap items-center gap-2'
const STACK_FIELD = 'flex flex-col gap-1.5'
const STACK = 'flex flex-col gap-2'
const STRONG_LABEL = 'font-semibold text-app-surface-text'

type Props = {
  functionSelection?: FunctionImportSelection
  projectId?: string; datasets?: string[]; files?: Record<string,string>; bindFile?: (key:string,id:string)=>void
  open: boolean
  kind: CandidateChainKind
  candidateId?: string
  matchContext?: ApiMatchContext
  uiSelection?: { names: string[]; selected: string[]; change: (names: string[]) => void }
  targetId: string
  targetOptions: { value: string; label: string }[]
  targetsLoading: boolean
  targetsError: string | null
  preview: CurrentImportPreview | null
  loading: boolean
  onTargetChange: (value: string) => void
  onPreview: () => void
  onImport: () => void
  onClose: () => void
}

function ConflictCard({ conflict, index }: { conflict: Record<string, unknown>; index: number }) {
  const name = String(conflict.normalizedName || `冲突 ${index + 1}`)
  return <article className="rounded-[8px] border border-app-surface-border bg-app-surface p-3" aria-label={`冲突：${name}`}>
    <div className={ROW_WRAP}>
      <strong className="min-w-0 truncate text-[11.5px] text-app-surface-text" title={name}>{name}</strong>
      <span className="ml-auto shrink-0 rounded-[4px] border border-app-status-warning-border bg-app-status-warning-bg px-1.5 py-0.5 text-[9px] font-semibold text-app-status-warning-text">同名冲突</span>
    </div>
    <div className="mt-2 grid grid-cols-2 gap-2 max-[720px]:grid-cols-1">
      <div className="rounded-[6px] border border-app-status-warning-border bg-app-surface-hover p-2">
        <span className="mb-1 block text-[9.5px] text-app-surface-text-muted">已有用例</span>
        <pre className="m-0 max-h-40 overflow-auto whitespace-pre-wrap break-words text-[10px] leading-[1.5] text-app-surface-text">{JSON.stringify(conflict.existingCase, null, 2)}</pre>
      </div>
      <div className="rounded-[6px] border border-app-accent-border bg-app-accent-surface p-2">
        <span className="mb-1 block text-[9.5px] text-app-surface-text-muted">将导入的用例</span>
        <pre className="m-0 max-h-40 overflow-auto whitespace-pre-wrap break-words text-[10px] leading-[1.5] text-app-surface-text">{JSON.stringify(conflict.generatedCase, null, 2)}</pre>
      </div>
    </div>
  </article>
}

/** 最终阶段的正式导入：侧栏或底栏只放入口，预览、冲突对比和确认都在弹窗内完成。 */
export function CandidateImportModal({
  uiSelection, functionSelection, projectId, datasets, files, bindFile, open, kind, candidateId, matchContext, targetId, targetOptions, targetsLoading, targetsError, preview, loading,
  onTargetChange, onPreview, onImport, onClose,
}: Props) {
  const previewSection = useRef<HTMLElement>(null)
  const selectedCount = functionSelection?.selectedFunctionKeys.length ?? 0
  const targetReady = kind === 'function' ? selectedCount > 0 : kind === 'ui' || (Boolean(targetId) && (datasets ?? []).every(key => files?.[key]))
  const needsTarget = kind !== 'function'

  return <Modal
    open={open}
    title="导入正式用例"
    width="min(880px, calc(100vw - 32px))"
    centered
    destroyOnHidden
    footer={<div className={ROW_WRAP}>
      {kind === 'function' && preview?.requiresConfirmation
        ? <Button type="link" size="small" onClick={() => previewSection.current?.focus()}>查看 {preview.conflicts.length} 个同名冲突</Button>
        : <span className="text-[10px] text-app-surface-text-muted">导入后可在正式用例库查看</span>}
      <span className="ml-auto flex flex-wrap justify-end gap-2">
        <Button onClick={onClose}>取消</Button>
        {preview ? <Button loading={loading} onClick={onPreview}>重新预览</Button> : null}
        {preview
          ? <Button type="primary" loading={loading} onClick={onImport}>{preview.requiresConfirmation ? '确认覆盖并导入' : '确认导入'}{kind === 'function' && ` (${selectedCount})`}</Button>
          : <Button type="primary" loading={loading} disabled={!targetReady} onClick={onPreview}>预览导入</Button>}
      </span>
    </div>}
    onCancel={onClose}
    styles={{ body: { maxHeight: 'calc(100vh - 240px)', overflowY: 'auto' } }}
  >
    <div className="flex flex-col gap-4 pt-1">
      <div className="flex flex-wrap items-center gap-2 text-[11px] text-app-surface-text-muted">
        <span className="inline-flex items-center rounded-[5px] border border-app-accent-border bg-app-accent-surface px-1.5 py-0.5 text-[9.5px] font-semibold text-app-accent">最终阶段</span>
        <span>{kind === 'function' ? '按模块归入功能测试集' : kind === 'ui' ? '导入项目 UI 用例库' : '导入到所选正式目标'}</span>
        {candidateId ? <span className="ml-auto font-mono text-[10px]">当前采用 {candidateId.slice(0, 8)}</span> : null}
      </div>

      {kind === 'function' && functionSelection && <div inert={loading && Boolean(preview)}>
        <FunctionImportSelectionTree {...functionSelection} />
      </div>}
      <section className={STACK_FIELD} aria-label="导入目标">
        <span className="text-[12px] font-semibold text-app-surface-text">导入目标</span>
        {kind === 'ui' ? <>
          <strong>当前项目 · UI 用例库</strong>
          {uiSelection && uiSelection.names.length > 0 && <Select mode="multiple" allowClear maxTagCount="responsive"
            aria-label="选择导入的 UI 用例" placeholder="全部 UI 用例（可选取部分）" options={uiSelection.names.map(value => ({ value, label: value }))}
            value={uiSelection.selected} onChange={uiSelection.change} />}
          <Select allowClear aria-label="顺手加入 UI 测试集" placeholder="顺手加入 UI 测试集（可选）" options={targetOptions}
            value={targetId || undefined} loading={targetsLoading} onChange={value => onTargetChange(value ?? '')} />
          {targetsError && <Alert type="warning" title={targetsError} />}
        </> : needsTarget ? <>
          <Select
            className="w-full max-w-[420px]"
            aria-label="正式导入目标"
            placeholder="选择正式目标"
            value={targetId || undefined}
            options={targetOptions}
            loading={targetsLoading}
            onChange={onTargetChange}
          />
          {kind === 'perf' && projectId && datasets?.map(key => <div className={ROW_WRAP} key={key}>
            <span>{key}</span>
            <TestDataPickerButton projectId={projectId} label={files?.[key] ? '切换数据版本' : '绑定测试数据'} currentFileId={files?.[key]}
              accepts={file => /^[A-Za-z0-9][A-Za-z0-9._-]*\.(csv|json)$/.test(file.filename)}
              onSelect={file => bindFile?.(key,file.fileId)} />
            <code>{files?.[key]}</code>
          </div>)}
          {targetsError ? <Alert showIcon type="error" title={targetsError} /> : null}
          {!targetsLoading && !targetsError && targetOptions.length === 0 ? <Alert showIcon type="warning" title="暂无可导入的正式目标" /> : null}
        </> : <div className="flex flex-wrap items-center gap-2 rounded-[7px] border border-app-surface-border bg-app-surface px-3 py-2 text-[11px]">
          <span className={STRONG_LABEL}>功能测试集</span>
          <span className="text-app-surface-text-muted">新增按模块归入，修改和失效保留原编号及测试集，复用仅记录引用</span>
        </div>}
      </section>

      {preview ? <section ref={previewSection} tabIndex={-1} className={STACK} aria-label="导入预览">
        {preview.uiImportItems?.map(item => <div className={STACK_FIELD} key={item.name}>
          <strong>{item.name} · {item.module} · {item.stepCount} 步 {item.conflictCaseId && '（同名冲突）'}</strong>
          {item.bindings.map(link => <div key={link.functionCaseId}>
            {link.functionCaseTitle} · {link.coverage === 'full' ? '完全覆盖' : '部分覆盖'} {link.limitations}
          </div>)}
          {!item.bindings.length && <span>未绑定功能用例</span>}
        </div>)}
        {preview.apiMatchCaseSources ? (matchContext && preview.candidateId === candidateId &&
          (!preview.apiMatchCaseSources.confirmationId || preview.apiMatchCaseSources.confirmationId === matchContext.confirmationId)
          ? <ApiMatchArtifactSource context={matchContext} generated={preview.apiMatchCaseSources} />
          : <><ApiMatchCaseSourceList rows={preview.apiMatchCaseSources.cases} />
            <ApiMatchOutputCoverage gaps={preview.apiMatchCaseSources.coverageGaps} /></>) : null}
        <Alert
          showIcon
          type={preview.requiresConfirmation ? 'warning' : 'info'}
          title={preview.requiresConfirmation ? `有 ${preview.conflicts.length} 个同名冲突，确认后将覆盖同名用例` : '预览完成，没有同名冲突'}
        />
        {preview.conflicts.length ? <div className={STACK}>{preview.conflicts.map((conflict, index) => <ConflictCard key={index} conflict={conflict} index={index} />)}</div> : null}
      </section> : <div className="rounded-[8px] border border-dashed border-app-surface-border px-3 py-4 text-[11px] leading-[1.6] text-app-surface-text-muted">
        先预览将导入的内容和同名冲突；确认后写入正式用例库。
      </div>}
    </div>
  </Modal>
}
