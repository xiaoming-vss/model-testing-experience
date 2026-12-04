import { Alert, Descriptions, Modal, Skeleton } from 'antd'
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { interfaceLibraryApi } from '@/features/interface-library/api/interfaceLibrary.api'
import type { ApiInterface } from '@/features/interface-library/types'
import { getErrorMessage } from '@/utils/format'
import type { MatchAction, MatchActionResult, MatchSelection } from '../api/apiInterfaceMatch.api'
import { ApiInterfaceSelector } from './ApiInterfaceSelector'
import { matchDetailClass } from './apiMatchLayout'

export type MatchInterfacePicker = {
  action: MatchAction
  match: MatchActionResult
  selected?: MatchSelection | null
  previewId?: string
  previewVersion?: number
}

function DefinitionView({ item }: { item: ApiInterface }) {
  const fields = [item.headers, item.pathParams, item.queryParams].flat().map(field => field.name)
  return <div className={matchDetailClass}>
    <Descriptions size="small" column={1} items={[
      { key: 'name', label: '接口', children: item.name },
      { key: 'path', label: '请求', children: `${item.method} ${item.fullPath ?? item.path}` },
      { key: 'repo', label: '软件仓库', children: item.softwareRepositoryName },
      { key: 'version', label: '记录版本', children: item.version },
      { key: 'params', label: '请求参数', children: fields.join('、') || '无' },
      { key: 'status', label: '响应状态码', children: item.responseStatus },
    ]} />
    <details>
      <summary>请求体与响应定义</summary>
      <pre className="whitespace-pre-wrap">{JSON.stringify({
        bodyType: item.bodyType, requestSchema: item.bodySchema, responseSchema: item.responseSchema,
      }, null, 2)}</pre>
    </details>
  </div>
}

export function ApiMatchInterfacePicker({ projectId, requirementId, picker, onClose, onSelect }: {
  projectId: string
  requirementId: string
  picker: MatchInterfacePicker
  onClose: () => void
  onSelect: (actionId: string, selection: MatchSelection) => void
}) {
  const [picked, setPicked] = useState(picker.selected?.interfaceId)
  const interfaceId = picker.previewId ?? picked
  const detail = useQuery({
    queryKey: ['apiMatchInterfaceDefinition', projectId, interfaceId],
    queryFn: () => interfaceLibraryApi.getApiInterface(interfaceId!),
    enabled: Boolean(interfaceId),
    retry: false,
    refetchOnMount: 'always',
  })
  const item = detail.isError ? undefined : detail.data
  const digest = item?.definitionDigest
  const comparedVersion = picker.previewVersion ?? (picker.selected?.interfaceId === item?.interfaceId ? picker.selected?.recordVersion : undefined)
  const title = `${picker.action.verb}${picker.action.object}`
  return <Modal open centered destroyOnHidden title={picker.previewId ? '接口定义' : `为「${title}」补选接口`}
    onCancel={onClose} cancelText="返回" okText="保存选择"
    footer={picker.previewId ? null : undefined}
    okButtonProps={{ disabled: !digest || detail.isFetching }}
    onOk={() => {
      if (!item || !digest || detail.isFetching) return
      const known = picker.match.assessments.some(({ candidateRef }) => candidateRef.interfaceId === item.interfaceId)
      onSelect(picker.action.actionId, {
        interfaceId: item.interfaceId, definitionDigest: digest, recordVersion: item.version,
        origin: known ? 'candidate' : 'manual_supplement',
      })
    }}>
    {picker.previewId ? null : <ApiInterfaceSelector projectId={projectId} requirementId={requirementId}
      value={picked ? [picked] : []} onChange={ids => setPicked(ids[0])} single />}
    <div className="mt-4 max-h-[50vh] overflow-auto">
      {interfaceId && detail.isFetching ? <Skeleton paragraph={{ rows: 2 }} /> : null}
      {detail.isError ? <Alert type="error" showIcon title={getErrorMessage(detail.error)} /> : null}
      {item && !detail.isFetching ? <>
        {comparedVersion && comparedVersion !== item.version
          ? <Alert showIcon type="warning" title={`匹配记录 v${comparedVersion}，当前版本 v${item.version}`} /> : null}
        <DefinitionView item={item} />
        {!picker.previewId && !digest ? <Alert type="warning" title="未取得接口定义摘要，暂时无法保存补选。" /> : null}
      </> : null}
    </div>
  </Modal>
}
