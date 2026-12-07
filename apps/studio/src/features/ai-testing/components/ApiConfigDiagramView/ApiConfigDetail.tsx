import { CopyOutlined, KeyOutlined, LockOutlined, SafetyCertificateOutlined } from '@ant-design/icons'
import { useId, type ReactNode } from 'react'
import { TextCodeEditor } from '@/shared/components/TextCodeEditor/TextCodeEditor'
import { stringifyCompact, type ApiConfigCaseView } from '../../utils/apiConfigDiagram'
import type { ApiConfigContractView } from '../../utils/apiConfigContract'
import { ApiConfigFieldTable } from './ApiConfigFieldTable'
import { ApiConfigRequestSection, type ApiConfigRequestGroup } from './ApiConfigRequestSection'
import { ApiConfigRuleSection } from './ApiConfigRuleSection'
import {
  AUTH_CHIP,
  COPY_BUTTON,
  DETAIL_FOOT,
  DETAIL_HEAD,
  DETAIL_PANEL,
  DETAIL_TITLE,
  KEY_CHIP,
  KEY_CHIP_BUTTON,
  KEY_NOTE,
  META_ROW,
  META_SEP,
  METHOD_BASE,
  ORDER_TEXT,
  PATH_CODE,
  PATH_VARIABLE,
  SECTION,
  SECTION_COUNT,
  SECTION_DESC,
  SECTION_HEAD,
  SECTION_KEY,
  SECTION_TITLE,
  SIGNAL_EMPTY,
  SIGNAL_GRID,
  SIGNAL_ITEM,
  SIGNAL_LABEL,
  SIGNAL_VALUE,
  STRONG_TEXT,
  TITLE_ROW,
  VAR_CHIP,
  methodTone,
} from './apiConfigClasses'

export function PathText({ path }: { path: string }) {
  return <>{path.split(/(\{\{[^}]+\}\}|\{[^}]+\})/g).map((part, index) => {
    const isVariable = /^\{\{[^}]+\}\}$|^\{[^}]+\}$/.test(part)
    return isVariable ? <span key={`${part}-${index}`} className={PATH_VARIABLE}>{part}</span> : <span key={`${part}-${index}`}>{part}</span>
  })}</>
}

export function ApiConfigDetail({ apiCase, contract, review, onCopyPath, onJumpToKey, collapsedPaths, onTogglePath, idPrefix }: {
  apiCase: ApiConfigCaseView
  contract: ApiConfigContractView
  review?: { header: ReactNode; yaml: string | null; wholeYaml: boolean }
  onCopyPath: () => void
  onJumpToKey: (path: string) => void
  collapsedPaths: Set<string>
  onTogglePath: (path: string) => void
  idPrefix: string
}) {
  const responseTitleId = useId()
  const groups: ApiConfigRequestGroup[] = [
    ...(contract.headers.length ? [{ key: 'headers', title: '请求头', rows: contract.headers, variant: 'header' as const }] : []),
    ...(contract.pathParams.length ? [{ key: 'path', title: 'Path', rows: contract.pathParams, variant: 'field' as const }] : []),
    ...(contract.query.length ? [{ key: 'query', title: 'Query', rows: contract.query, variant: 'field' as const }] : []),
    ...(contract.body.length || contract.rawBody ? [{
      key: 'body',
      title: contract.bodyLabel,
      rows: contract.body,
      variant: 'field' as const,
      ...(contract.rawBody ? { rawBody: contract.rawBody } : {}),
    }] : []),
  ]
  const markedKeyCount = contract.keyExtractions.length
  const keyCount = review ? apiCase.extractRules.length || markedKeyCount : markedKeyCount
  const keyNote = !review && contract.keyExtractions.length === 1 ? contract.keyExtractions[0].description : ''

  const header = review?.header ?? <header className={DETAIL_HEAD}>
      <div className={TITLE_ROW}>
        <span className={`${METHOD_BASE} ${methodTone(apiCase.method)}`}>{apiCase.method}</span>
        <h2 className={DETAIL_TITLE}>{apiCase.name}</h2>
        {apiCase.orderNo ? <span className={ORDER_TEXT}>#{apiCase.orderNo}</span> : null}
        <button type="button" className={COPY_BUTTON} aria-label="复制接口路径" title="复制接口路径" onClick={onCopyPath}>
          <CopyOutlined aria-hidden />
        </button>
      </div>
        <div className="mt-2">
          <code className={PATH_CODE}><PathText path={apiCase.path} /></code>
        </div>
        <div className={META_ROW}>
          <span><b className={STRONG_TEXT}>{contract.requestFieldCount}</b> 请求字段</span>
          <span className={META_SEP} aria-hidden />
          <span><b className={STRONG_TEXT}>{contract.responseFieldCount}</b> 响应字段</span>
          <span className={META_SEP} aria-hidden />
          <span>认证头 <b className={STRONG_TEXT}>{contract.authHeader ? 1 : 0}</b></span>
        </div>
  </header>

  const fields = <>
      <div className={SIGNAL_GRID} aria-label="契约摘要">
        <div className={SIGNAL_ITEM}>
          <span className={SIGNAL_LABEL}>变量依赖</span>
          <div className={SIGNAL_VALUE}>{apiCase.usedVariables.length
            ? apiCase.usedVariables.map((variable) => <span key={variable} className={VAR_CHIP}>{variable}</span>)
            : <span className={SIGNAL_EMPTY}>无</span>}</div>
        </div>
        <div className={SIGNAL_ITEM}>
          <span className={SIGNAL_LABEL}>关键提取</span>
          <div className={SIGNAL_VALUE}>
            {contract.keyExtractions.map((row) => <button key={row.path} type="button" className={KEY_CHIP_BUTTON} title={row.description || row.path}
              onClick={() => onJumpToKey(row.path)}>{row.path}</button>)}
            {review && !markedKeyCount ? apiCase.extractRules.map((rule, index) =>
              <span key={`${rule.name}-${index}`} className={KEY_CHIP} title={rule.detail}>{rule.name}</span>) : null}
            {!keyCount ? <span className={SIGNAL_EMPTY}>无</span> : null}
            {keyNote ? <span className={KEY_NOTE}>{keyNote}</span> : null}
          </div>
        </div>
        <div className={SIGNAL_ITEM}>
          <span className={SIGNAL_LABEL}>认证头</span>
          <div className={SIGNAL_VALUE}>{contract.authHeader
            ? <span className={AUTH_CHIP} title={contract.authHeader.value}><SafetyCertificateOutlined aria-hidden />{contract.authHeader.name}</span>
            : <span className={SIGNAL_EMPTY}>未提取</span>}</div>
        </div>
      </div>

      {groups.length || review ? <ApiConfigRequestSection groups={groups} caseKey={apiCase.key} idPrefix={idPrefix}
        collapsedPaths={collapsedPaths} onTogglePath={onTogglePath} review={Boolean(review)} /> : null}

      {contract.response.length || review ? <section className={SECTION} aria-labelledby={responseTitleId}>
        <header className={SECTION_HEAD}>
          <h2 id={responseTitleId} className={SECTION_TITLE}>响应</h2>
          <span className={SECTION_COUNT}>{contract.responseFieldCount} 个字段</span>
          <span className={SECTION_DESC}>{keyCount ? `${keyCount} 个关键提取` : '无关键提取'}</span>
          {markedKeyCount ? <span className={SECTION_KEY}><KeyOutlined aria-hidden />关键字段已标记</span> : null}
        </header>
        {contract.response.length ? <ApiConfigFieldTable rows={contract.response} variant="field" label="响应字段" caseKey={apiCase.key} section="response"
          idPrefix={idPrefix} collapsedPaths={collapsedPaths} onTogglePath={onTogglePath} review={Boolean(review)} />
          : <p className="m-0 text-[12px] text-[var(--ai-text-secondary)] whitespace-pre-wrap [overflow-wrap:anywhere]">
            {apiCase.response === undefined ? '产物未提供响应结构。仍可查看断言规则。'
              : stringifyCompact(apiCase.response) === '{}' ? '产物提供了空响应对象 {}。' : stringifyCompact(apiCase.response)}
          </p>}
      </section> : null}
  </>

  return <section aria-label="接口详情" className={review ? 'flex min-h-0 min-w-0 flex-col bg-[var(--app-surface)]' : DETAIL_PANEL}>
    {header}
    {review ? <div className="min-h-0 flex-1 overflow-y-auto px-4 pt-4 pb-4" data-api-review-body>
      {review.yaml !== null ? <>
        {review.wholeYaml ? <p role="status" className="mt-0 mb-3 text-[12px] text-[var(--ai-text-secondary)]">当前用例无法安全提取为单条 YAML，已显示整份原文。</p> : null}
        <TextCodeEditor value={review.yaml} language="yaml" ariaLabel={review.wholeYaml ? '候选原文 YAML' : '当前用例 YAML'} readOnly flat />
      </>
        : <>
          <div className="grid min-w-0 gap-5 @[65rem]:grid-cols-[minmax(0,1.8fr)_minmax(0,1fr)]">
            <div className="min-w-0">{fields}</div>
            <ApiConfigRuleSection extractRules={apiCase.extractRules} assertRules={apiCase.assertRules} />
          </div>
          <div className={DETAIL_FOOT}><LockOutlined aria-hidden />候选用例只读预览</div>
        </>}
    </div> : <>
      {fields}
      <div className={DETAIL_FOOT}><LockOutlined aria-hidden />提取结果为只读契约，生成用例时按此字段结构执行。</div>
    </>}
  </section>
}
