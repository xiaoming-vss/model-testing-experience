import { Alert, Button, Input, Modal, Spin } from 'antd'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ApiError } from '@/shared/api/request'
import { usePendingRequestId } from '@/shared/hooks/usePendingRequestId'
import type { ScenarioCollectionSource } from '../api/apiDependency.contract'
import { configErrorData, interfaceConfigApi } from '../api/interfaceConfig.api'
import { configErrorLabel } from '../hooks/useInterfaceConfig'
import { useScenarioCurrentGuard } from '../hooks/useScenarioCurrentGuard'
import { ARTIFACT_MODAL_WIDTH } from './artifactModalLayout'
import { DependencyEvidence } from './ApiDependencyInspector'
import { matchHeadingClass } from './apiMatchLayout'
import chainStyles from '../styles/generation-chain.module.css'

const collectionNameLimit = 100
const targetPointer = (target: string[]) => '/' + target.map(part => part.replaceAll('~', '~0').replaceAll('/', '~1')).join('/')

export function ApiScenarioCollection({ requirementId, source, canImport, currentSource = false }: {
  requirementId: string
  source: ScenarioCollectionSource
  canImport: boolean
  currentSource?: boolean
}) {
  const [open, setOpen] = useState(false)
  const [editedName, setEditedName] = useState<string>()
  const pendingRequest = usePendingRequestId()
  const client = useQueryClient()
  const guard = useScenarioCurrentGuard(requirementId, source, currentSource)
  const requestSource = currentSource ? { ...source, requireCurrent: true as const } : source
  function assertCurrentSource() {
    if (!guard.canSend()) throw new Error('请等待当前采用版本确认后重试。')
  }
  const onError = (error: unknown) => guard.onConflict(error, () => setOpen(false))
  const preview = useMutation({
    mutationFn: async () => {
      assertCurrentSource()
      return interfaceConfigApi.previewScenario(requirementId, requestSource)
    },
    onError,
  })
  const imported = useMutation({
    mutationFn: async (body: { name: string; requestId: string }) => {
      assertCurrentSource()
      return interfaceConfigApi.importScenario(requirementId, { ...requestSource, ...body })
    },
    onError,
    onSuccess: () => {
      pendingRequest.clear()
      return client.invalidateQueries({ queryKey: ['apiCollections'] })
    },
  })
  const result = preview.data
  const collectionName = editedName ?? result?.title ?? ''
  const name = collectionName.trim()
  const importError = imported.variables?.name === name ? imported.error : null
  const duplicateName = importError instanceof ApiError && importError.status === 409 && importError.code === 2302
  const nameTooLong = [...name].length > collectionNameLimit
  const canSubmit = Boolean(result && canImport && name && !nameTooLong && !duplicateName && !imported.isPending && !imported.data && !guard.blocked)
  const error = preview.error ?? importError
  const gaps = configErrorData(error)?.validation?.scenarios.find(item => item.scenarioId === source.scenarioId)?.gaps ?? []
  function showPreview() {
    if (!guard.canSend()) return
    setOpen(true)
    if (!result && !preview.isPending) preview.mutate()
  }
  function importCollection() {
    if (!canSubmit || !guard.canSend()) return
    const key = JSON.stringify([requirementId, source.candidateId, source.contentToken, source.scenarioId, name])
    imported.mutate({ name, requestId: pendingRequest.forInput(key) })
  }
  return <>
    <Button size="small" disabled={guard.blocked} onClick={showPreview}>生成场景预览</Button>
    <Modal open={open} onCancel={() => setOpen(false)} title="场景集合预览" width={ARTIFACT_MODAL_WIDTH} centered
      wrapClassName={`${chainStyles.scope} tp-surface`} className="generation-chain-modal"
      footer={canImport ? [
        <Button key="close" onClick={() => setOpen(false)}>关闭</Button>,
        canImport && <Button key="import" type="primary" disabled={!canSubmit} loading={imported.isPending}
          onClick={importCollection}>{importError ? '重试导入' : '导入为 API 集合'}</Button>,
      ] : null}>
      <div className="min-w-0 space-y-3 overflow-y-auto p-4">
        {guard.blocked && <Alert type="info" showIcon title="正在确认当前采用版本，场景操作已暂停。" />}
        {preview.isPending && <Spin />}
        {error != null && <Alert type="error" showIcon title={duplicateName ? '该 API 集合名称已存在，请修改后再导入。' : configErrorLabel(error)}
          description={gaps.length ? <ul className="list-inside list-disc">{gaps.map((gap, index) => <li key={index}>{gap.detail}{gap.field && <> · <code>{gap.field}</code></>}</li>)}</ul> : undefined}
          action={preview.isError ? <Button size="small" disabled={guard.blocked} onClick={showPreview}>重试预览</Button> : undefined} />}
        {imported.data && <Alert type="success" showIcon title={`已导入 ${imported.data.importedCaseCount} 个步骤`}
          action={<Link className="text-(--srf-accent)" to={`/api-automation/collections/${encodeURIComponent(imported.data.collectionId)}`}>查看 API 集合</Link>} />}
        {result && <>
          <h3 className={`${matchHeadingClass} text-sm`}>{result.title}</h3>
          {canImport && <div className="max-w-md">
            <label>
              集合名称
              <Input className="mt-1" value={collectionName} onChange={event => setEditedName(event.target.value)}
                disabled={imported.isPending || Boolean(imported.data)} status={duplicateName || nameTooLong ? 'error' : undefined}
                aria-invalid={duplicateName || nameTooLong} onPressEnter={importCollection} />
            </label>
            {nameTooLong && <Alert className="mt-2" type="error" title={`集合名称最多 ${collectionNameLimit} 个字符。`} />}
          </div>}
          {result.inputs.length > 0 && <Alert type="info" title="运行前请在所选 API 环境中设置场景变量"
            description={result.inputs.map((input, index) => <div key={index}><code>{input.name}</code> → <code>{input.toPointer}</code></div>)} />}
          <ol className="list-inside list-decimal space-y-3 p-0">
            {result.items.map(item => <li key={item.stepId} className="min-w-0 rounded-lg border border-(--srf-card-border) p-3">
              <strong>{item.name}</strong>
              <code className="mt-1 block text-xs [overflow-wrap:anywhere]">{item.request.method} {item.request.url}</code>
              {item.step && <div className="mt-2 space-y-1 [overflow-wrap:anywhere]">
                <strong className="text-xs">冻结步骤来源</strong>
                <DependencyEvidence value={item.step} />
                <p className="text-xs">接口 <code>{item.step.interfaceId}</code>
                  {item.step.recordVersion != null && <> · 定义版本 {item.step.recordVersion}</>}
                  {item.step.definitionDigest && <> · 摘要 <code>{item.step.definitionDigest}</code></>}
                </p>
              </div>}
              {Boolean(item.bindings?.length) && <div className="mt-2 text-xs [overflow-wrap:anywhere]">
                <strong>变量绑定</strong>
                <ul className="my-1 list-inside list-disc">
                  {item.bindings.map(binding => <li key={JSON.stringify(binding.target)}>
                    <code>{binding.name}</code> → <code>{targetPointer(binding.target)}</code>
                    {' · '}{binding.valueType}{' · '}{binding.external ? '环境输入' : '上游响应'}
                  </li>)}
                </ul>
              </div>}
              <details className="mt-2">
                <summary className="cursor-pointer text-xs">请求、提取规则与断言</summary>
                <pre className="mt-2 max-w-full whitespace-pre-wrap rounded-md bg-(--srf-hover) p-2 text-xs [overflow-wrap:anywhere]">
                  {JSON.stringify({ 请求: item.request, 提取规则: item.extractRules, 断言: item.assertRules }, null, 2)}
                </pre>
              </details>
            </li>)}
          </ol>
        </>}
      </div>
    </Modal>
  </>
}
