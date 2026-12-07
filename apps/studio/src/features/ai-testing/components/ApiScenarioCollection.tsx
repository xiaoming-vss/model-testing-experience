import { Alert, Button, Modal, Spin } from 'antd'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { randomId } from '@/shared/utils/crypto'
import type { ScenarioCollectionSource } from '../api/apiDependency.contract'
import { configErrorData, interfaceConfigApi } from '../api/interfaceConfig.api'
import { configErrorLabel } from '../hooks/useInterfaceConfig'
import { ARTIFACT_MODAL_WIDTH } from './artifactModalLayout'
import { matchHeadingClass } from './apiMatchLayout'
import chainStyles from '../styles/generation-chain.module.css'

export function ApiScenarioCollection({ requirementId, source, canImport }: {
  requirementId: string
  source: ScenarioCollectionSource
  canImport: boolean
}) {
  const [open, setOpen] = useState(false)
  const requestId = useRef<string>(undefined)
  const client = useQueryClient()
  const preview = useMutation({ mutationFn: () => interfaceConfigApi.previewScenario(requirementId, source) })
  const imported = useMutation({
    mutationFn: (body: { name: string; requestId: string }) => interfaceConfigApi.importScenario(requirementId, { ...source, ...body }),
    onSuccess: () => client.invalidateQueries({ queryKey: ['apiCollections'] }),
  })
  const result = preview.data
  const error = preview.error ?? imported.error
  const gaps = configErrorData(error)?.validation?.scenarios.find(item => item.scenarioId === source.scenarioId)?.gaps ?? []
  function showPreview() {
    setOpen(true)
    if (!result && !preview.isPending) preview.mutate()
  }
  function importCollection() {
    if (!result || !canImport || imported.isPending || imported.data) return
    requestId.current ??= randomId()
    imported.mutate({ name: result.title, requestId: requestId.current })
  }
  return <>
    <Button size="small" onClick={showPreview}>生成场景预览</Button>
    <Modal open={open} onCancel={() => setOpen(false)} title="场景集合预览" width={ARTIFACT_MODAL_WIDTH} centered
      wrapClassName={`${chainStyles.scope} tp-surface`} className="generation-chain-modal"
      footer={[
        <Button key="close" onClick={() => setOpen(false)}>关闭</Button>,
        canImport && <Button key="import" type="primary" disabled={!result || Boolean(imported.data)} loading={imported.isPending}
          onClick={importCollection}>{imported.isError ? '重试导入' : '导入为 API 集合'}</Button>,
      ]}>
      <div className="min-w-0 space-y-3 overflow-y-auto p-4">
        {preview.isPending && <Spin />}
        {error && <Alert type="error" showIcon title={configErrorLabel(error)}
          description={gaps.length ? <ul className="list-inside list-disc">{gaps.map((gap, index) => <li key={index}>{gap.detail}{gap.field && <> · <code>{gap.field}</code></>}</li>)}</ul> : undefined}
          action={preview.isError ? <Button size="small" onClick={() => preview.mutate()}>重试预览</Button> : undefined} />}
        {imported.data && <Alert type="success" showIcon title={`已导入 ${imported.data.importedCaseCount} 个步骤`}
          action={<Link className="text-(--srf-accent)" to={`/api-automation/collections/${encodeURIComponent(imported.data.collectionId)}`}>查看 API 集合</Link>} />}
        {result && <>
          <h3 className={`${matchHeadingClass} text-sm`}>{result.title}</h3>
          {result.inputs.length > 0 && <Alert type="info" title="运行前请在所选 API 环境中设置场景变量"
            description={result.inputs.map((input, index) => <div key={index}><code>{input.name}</code> → <code>{input.toPointer}</code></div>)} />}
          <ol className="list-inside list-decimal space-y-3 p-0">
            {result.items.map(item => <li key={item.stepId} className="min-w-0 rounded-lg border border-(--srf-card-border) p-3">
              <strong>{item.name}</strong>
              <code className="mt-1 block text-xs [overflow-wrap:anywhere]">{item.request.method} {item.request.url}</code>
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
