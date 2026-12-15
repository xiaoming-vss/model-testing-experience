import { CopyOutlined, DeleteOutlined, SaveOutlined } from '@ant-design/icons'
import { Button, Input, Select, Tag, Tooltip } from 'antd'
import { InterfaceBodyPanel } from './InterfaceBodyPanel'
import { InterfaceHeadersPanel } from './InterfaceHeadersPanel'
import { InterfaceOpenTabsBar } from './InterfaceOpenTabsBar'
import { InterfaceParamsPanel } from './InterfaceParamsPanel'
import { InterfaceResponsePanel } from './InterfaceResponsePanel'
import { InterfaceSettingsPanel } from './InterfaceSettingsPanel'
import { httpMethodKey } from '@/shared/utils/httpMethod'
import { INTERFACE_METHODS } from '../utils/interfaceForm'
import { formatTime } from '@/utils/format'
import { message } from '@/shared/utils/feedback'
import titleStyles from '@/shared/styles/editor-title-input.module.css'
import type { InterfaceDetailPageModel } from '../hooks/useInterfaceDetailPage'

function requestAddress(basePath: string, path: string) {
  if (!basePath) return path
  if (!path) return basePath
  return `${basePath.replace(/\/+$/, '')}/${path.replace(/^\/+/, '')}`
}

function InterfaceEditorHeader({ page }: { page: InterfaceDetailPageModel }) {
  const {
    draft,
    interfaceId,
    isCreate,
    canWrite,
    editLocked,
    dirty,
    repositories,
    selectedRepository,
    interfaceInActiveProject,
    isSaving,
    isDeleting,
    isTargetBusy,
    saveLocked,
    submitSave,
    confirmDelete,
    patch,
    changeRepository,
  } = page
  if (!draft) return null

  const repositoryName =
    draft.softwareRepositoryName || selectedRepository?.name || ''
  const saveDisabled =
    !draft.name.trim() ||
    !draft.path.trim() ||
    !draft.softwareRepositoryId ||
    !interfaceInActiveProject ||
    (!isCreate && draft.interfaceId !== interfaceId)
  const stateLabel = isSaving
    ? '保存中…'
    : isCreate
      ? dirty
        ? '有未保存的修改'
        : '新建接口'
      : dirty
        ? '有未保存的修改'
        : '已保存'
  const stateDot = isSaving
    ? 'bg-[var(--srf-accent)]'
    : isCreate && !dirty
      ? 'bg-[var(--srf-text-muted)]'
      : dirty
        ? 'bg-[var(--app-status-warning-text)]'
        : 'bg-[var(--srf-result-passed)]'

  const estimatedTitleWidth = Math.min(
    440,
    Math.max(
      140,
      Array.from(draft.name || '').reduce(
        (sum, char) => sum + (char.charCodeAt(0) > 127 ? 20 : 11),
        28,
      ),
    ),
  )

  return (
    <div className="if-editor-head flex flex-none flex-col gap-1 px-4 pb-2 pt-3">
      <div className="if-editor-title-row flex min-w-0 flex-wrap items-center gap-2">
        <div className="flex min-w-0 flex-auto flex-wrap items-center gap-2.5">
          <div
            className="min-w-0 max-w-full flex-none"
            style={{ width: `${estimatedTitleWidth}px` }}
          >
            <Input
              className={titleStyles.titleInput}
              value={draft.name}
              maxLength={120}
              disabled={editLocked}
              placeholder={isCreate ? '输入接口名称' : '接口名称'}
              aria-label="接口名称"
              onChange={event => patch({ name: event.target.value })}
            />
          </div>
          {isCreate ? <Tag className="m-0">草稿</Tag> : null}
          {!canWrite ? <Tag className="m-0">只读成员 · 不可编辑</Tag> : null}
          <span
            className="if-editor-save-state inline-flex flex-none items-center gap-1.5 whitespace-nowrap text-[11px] text-[var(--srf-text-muted)]"
            role="status"
            aria-live="polite"
          >
            <i className={`h-1.5 w-1.5 flex-none rounded-full ${stateDot}`} aria-hidden />
            {stateLabel}
          </span>
        </div>

        <div className="ml-auto flex flex-none items-center gap-1.5">
          {canWrite && !isCreate ? (
            <Button
              type="text"
              danger
              size="small"
              aria-label="删除接口"
              icon={<DeleteOutlined />}
              loading={isDeleting}
              disabled={draft.interfaceId !== interfaceId || isTargetBusy}
              onClick={confirmDelete}
            >
              删除
            </Button>
          ) : null}
          {canWrite ? (
            <Button
              type="primary"
              size="small"
              aria-label={isCreate ? '创建接口' : '保存接口'}
              className="if-save-button"
              icon={<SaveOutlined />}
              loading={isSaving}
              disabled={saveDisabled || saveLocked}
              onClick={submitSave}
            >
              {isCreate ? '创建接口' : dirty ? '保存更改' : '保存'}
            </Button>
          ) : null}
        </div>
      </div>
      <div className="flex min-w-0 flex-wrap items-center gap-1.5 text-[11px] leading-5 text-[var(--srf-text-muted)]">
        {isCreate ? (
          <>
            <span>所属软件仓库</span>
            <Select
              className="if-app-select min-w-40"
              aria-label="所属软件仓库"
              value={draft.softwareRepositoryId || undefined}
              placeholder="选择软件仓库"
              disabled={editLocked}
              options={repositories.map(repository => ({
                label: repository.name,
                value: repository.softwareRepositoryId,
              }))}
              onChange={changeRepository}
            />
            <span aria-hidden>·</span>
          </>
        ) : (
          <>
            <span>{repositoryName || '未选择软件仓库'}</span>
            <span aria-hidden>·</span>
          </>
        )}
        <span>{draft.updatedAt ? `更新于 ${formatTime(draft.updatedAt)}` : '尚未保存'}</span>
      </div>
    </div>
  )
}

function InterfaceRequestBar({ page }: { page: InterfaceDetailPageModel }) {
  const {
    draft,
    editLocked,
    selectedRepository,
    patch,
    changePath,
  } = page
  if (!draft) return null

  const repositoryBasePath = selectedRepository?.basePath || ''
  const methodKey = httpMethodKey(draft.method)
  const address = requestAddress(repositoryBasePath, draft.path)

  async function copyAddress() {
    try {
      await navigator.clipboard.writeText(address)
      message.success('请求地址已复制')
    } catch {
      message.error('复制失败，请手动选择路径')
    }
  }

  const methodColorClass =
    methodKey === 'get'
      ? '[&_.ant-select-content]:text-[var(--srf-result-passed)] [&_.ant-select-selection-item]:text-[var(--srf-result-passed)]'
      : methodKey === 'post'
        ? '[&_.ant-select-content]:text-[var(--srf-accent)] [&_.ant-select-selection-item]:text-[var(--srf-accent)]'
        : methodKey === 'delete'
          ? '[&_.ant-select-content]:text-[var(--srf-result-failed)] [&_.ant-select-selection-item]:text-[var(--srf-result-failed)]'
          : methodKey === 'put' || methodKey === 'patch'
            ? '[&_.ant-select-content]:text-[var(--srf-result-blocked)] [&_.ant-select-selection-item]:text-[var(--srf-result-blocked)]'
            : ''

  return (
    <div className="if-request-bar flex flex-none items-center border-b border-[var(--srf-divider)] px-4 pb-[13px] pt-1">
      <div className="if-path-input-wrap flex min-h-9 min-w-0 flex-auto items-stretch overflow-hidden rounded-[9px] border border-[var(--srf-card-border)] bg-[var(--srf-card)] focus-within:border-[var(--srf-accent-border)] focus-within:shadow-[0_0_0_3px_var(--srf-accent-soft)]">
        <Select
          variant="borderless"
          className={`if-method-select if-method-${methodKey} ${methodColorClass} [&_.ant-select-content]:font-mono [&_.ant-select-content]:font-bold w-[96px] flex-none border-r border-[var(--srf-divider)] bg-[var(--srf-card-meta-bg)]`}
          aria-label="请求方法"
          value={draft.method}
          disabled={editLocked}
          options={INTERFACE_METHODS.map(method => ({ label: method, value: method }))}
          onChange={method => patch({ method })}
        />
        <span className="if-base-prefix flex max-w-[170px] flex-none items-center overflow-hidden text-ellipsis whitespace-nowrap border-r border-[var(--srf-divider)] bg-[var(--srf-card-meta-bg)] px-2.5 font-[ui-monospace,SFMono-Regular,Menlo,Consolas,monospace] text-[11px] text-[var(--srf-text-secondary)]" title={repositoryBasePath || '软件仓库未设置 base path'}>
          {repositoryBasePath || '/…'}
        </span>
        <Input
          className="if-path-input"
          value={draft.path}
          disabled={editLocked}
          placeholder="/orders/{orderId}"
          aria-label="接口路径"
          onChange={event => changePath(event.target.value)}
          onBlur={() => changePath(draft.path.trim())}
        />
        <div className="flex flex-none items-center border-l border-[var(--srf-divider)] px-1">
          <Tooltip title="复制请求地址">
            <Button
              type="text"
              className="if-copy-address flex-none"
              size="small"
              aria-label="复制请求地址"
              icon={<CopyOutlined />}
              disabled={!address.trim()}
              onClick={() => void copyAddress()}
            />
          </Tooltip>
        </div>
      </div>
    </div>
  )
}

function InterfaceEditorTabs({ page }: { page: InterfaceDetailPageModel }) {
  const { tabs, activeTab, setActiveTab } = page

  return (
    <div className="if-editor-tabs flex flex-none items-stretch gap-1 overflow-x-auto border-b border-[var(--srf-card-border)] px-4 [&>.shared-tab-motion-indicator]:hidden" role="tablist" aria-label="接口编辑分区">
      {tabs.map(tab => (
        <button
          key={tab.key}
          type="button"
          role="tab"
          id={`if-editor-tab-${tab.key}`}
          aria-controls={`if-editor-panel-${tab.key}`}
          aria-selected={activeTab === tab.key}
          className={`if-editor-tab relative inline-flex min-h-10 cursor-pointer items-center gap-[5px] whitespace-nowrap border-0 bg-transparent px-2.5 py-0 font-[inherit] text-[12px] font-semibold ${activeTab === tab.key ? ' is-active text-[var(--srf-accent)] after:absolute after:inset-x-2 after:-bottom-px after:h-0.5 after:rounded-t-[2px] after:bg-[var(--srf-accent)] after:content-[""]' : ' text-[var(--srf-text-secondary)] hover:text-[var(--srf-text)]'}`}
          onClick={() => setActiveTab(tab.key)}
        >
          {tab.label}
          {tab.count !== undefined ? <span className={`if-tab-count min-w-[17px] rounded-full px-[5px] text-center text-[10px] leading-[17px] ${activeTab === tab.key ? ' bg-[var(--srf-count-badge)] text-[var(--srf-accent-strong)]' : ' bg-[var(--srf-chip)] text-[var(--srf-text-muted)]'}`}>{tab.count}</span> : null}
        </button>
      ))}
    </div>
  )
}

function InterfaceEditorPanels({ page }: { page: InterfaceDetailPageModel }) {
  const {
    draft,
    editLocked,
    activeTab,
    jsonTexts,
    setJsonTexts,
    tagsText,
    setTagsText,
    allRequirements,
    patch,
  } = page
  if (!draft) return null

  return (
    <div
      className="if-editor-body min-h-0 flex-auto overflow-auto p-4"
      role="tabpanel"
      id={`if-editor-panel- ${activeTab}`}
      aria-labelledby={`if-editor-tab- ${activeTab}`}
    >
      {activeTab === 'params' ? (
        <div className="if-tab-section flex flex-col gap-[22px]">
          <InterfaceParamsPanel
            title="Path 参数"
            hint="路径占位符自动同步；Path 参数始终必填。"
            location="path"
            rows={draft.pathParams}
            readOnly={editLocked}
            onChange={rows => patch({ pathParams: rows })}
          />
          <InterfaceParamsPanel
            title="Query 参数"
            hint="查询参数会保存在接口定义中，后续可用于生成用例。"
            location="query"
            rows={draft.queryParams}
            readOnly={editLocked}
            onChange={rows => patch({ queryParams: rows })}
          />
        </div>
      ) : null}

      {activeTab === 'headers' ? (
        <div className="if-tab-section">
          <InterfaceHeadersPanel
            rows={draft.headers}
            readOnly={editLocked}
            onChange={rows => patch({ headers: rows })}
          />
        </div>
      ) : null}

      {activeTab === 'body' ? (
        <InterfaceBodyPanel
          draft={draft}
          readOnly={editLocked}
          schemaText={jsonTexts.bodySchema}
          exampleText={jsonTexts.bodyExample}
          onSchemaText={value => setJsonTexts(previous => ({ ...previous, bodySchema: value }))}
          onExampleText={value => setJsonTexts(previous => ({ ...previous, bodyExample: value }))}
          onChange={patch}
        />
      ) : null}

      {activeTab === 'response' ? (
        <InterfaceResponsePanel
          draft={draft}
          readOnly={editLocked}
          schemaText={jsonTexts.responseSchema}
          exampleText={jsonTexts.responseExample}
          onSchemaText={value => setJsonTexts(previous => ({ ...previous, responseSchema: value }))}
          onExampleText={value => setJsonTexts(previous => ({ ...previous, responseExample: value }))}
          onChange={patch}
        />
      ) : null}

      {activeTab === 'settings' ? (
        <InterfaceSettingsPanel
          draft={draft}
          readOnly={editLocked}
          tagsText={tagsText}
          onTagsText={setTagsText}
          requirementOptions={allRequirements}
          onChange={patch}
        />
      ) : null}
    </div>
  )
}

export function InterfaceEditorCard({ page }: { page: InterfaceDetailPageModel }) {
  const { draft, interfaceId, isCreate, dirty, canWrite, openTabs, closeTab, navigate } = page

  return (
    <section className="if-editor-card flex min-h-0 min-w-0 flex-auto flex-col overflow-hidden rounded-[var(--srf-radius-card)] border border-[var(--srf-card-border)] bg-[var(--srf-card)]">
      <InterfaceOpenTabsBar
        tabs={openTabs}
        activeId={interfaceId ?? draft?.interfaceId}
        isCreate={isCreate}
        dirty={dirty}
        canWrite={canWrite}
        onSelect={id => navigate(`/asset-library/interfaces/${id}`)}
        onClose={closeTab}
        onCreate={() =>
          navigate(
            draft?.softwareRepositoryId
              ? `/asset-library/interfaces/new?softwareRepositoryId=${encodeURIComponent(draft.softwareRepositoryId)}`
              : '/asset-library/interfaces/new',
          )
        }
      />
      <InterfaceEditorHeader page={page} />
      <InterfaceRequestBar page={page} />
      <InterfaceEditorTabs page={page} />
      <InterfaceEditorPanels page={page} />
    </section>
  )
}
