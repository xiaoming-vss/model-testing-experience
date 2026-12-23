import { Popconfirm, Space, Tooltip } from 'antd'
import type { TableProps } from 'antd'
import { ActionButton } from '@/shared/components/ActionButton'
import { CaseInvalidatedTag } from '@/shared/components/CaseInvalidatedTag'
import { libraryMonoCellClass, libraryNameButtonClass, libraryRowMainClass } from '@/shared/utils/libraryClasses'
import { actionsColumnTitleClass } from '@/shared/utils/surfaceClasses'
import type { UiCaseLibraryItem } from '../types'

export function formatUiModuleLabel(module?: string | null) {
  return module?.trim() ? module : '未分组'
}

export function buildUiCaseLibraryColumns({
  canWrite,
  onOpen,
  onDelete,
}: {
  canWrite: boolean
  onOpen: (caseId: string) => void
  onDelete: (caseId: string) => void
}): TableProps<UiCaseLibraryItem>['columns'] {
  return [
    {
      title: '用例名称',
      key: 'name',
      render: (_, item) => (
        <div className={libraryRowMainClass}>
          <button
            type="button"
            title={item.name}
            className={libraryNameButtonClass}
            onClick={event => {
              event.stopPropagation()
              onOpen(item.caseId)
            }}
          >
            {item.name}
          </button>
          <CaseInvalidatedTag invalidatedAt={item.invalidatedAt} />
        </div>
      ),
    },
    {
      title: '前端应用',
      dataIndex: 'softwareRepositoryName',
      width: 140,
      ellipsis: true,
      render: (value: string | null) =>
        value ? <span title={value}>{value}</span> : <span className="text-[var(--srf-text-secondary)]">未关联</span>,
    },
    {
      title: '业务模块',
      dataIndex: 'module',
      width: 120,
      ellipsis: true,
      render: (value: string) =>
        value?.trim() ? <span title={value}>{value}</span> : <span className="text-[var(--srf-text-secondary)]">未分组</span>,
    },
    {
      title: '步骤',
      dataIndex: 'stepCount',
      width: 72,
      align: 'right',
      render: (count: number) => <span className={libraryMonoCellClass}>{count}</span>,
    },
    {
      title: '功能用例',
      key: 'functionLinks',
      width: 120,
      render: (_, item) =>
        item.functionLinks.some(link => link.needsReview) ? (
          <span className="tp-tone-tag tone-amber">待复核</span>
        ) : item.functionLinks.length ? (
          <span className="tp-tone-tag tone-blue">已绑定 {item.functionLinks.length}</span>
        ) : (
          <span className="text-[var(--srf-text-secondary)]">未绑定</span>
        ),
    },
    {
      title: '测试集引用',
      dataIndex: 'suiteRefCount',
      width: 100,
      align: 'right',
      render: (count: number) => <span className={libraryMonoCellClass}>{count}</span>,
    },
    {
      title: <span className={actionsColumnTitleClass} style={{ width: 64 }}>操作</span>,
      key: 'actions',
      width: 108,
      align: 'right',
      render: (_, item) => (
        <Space
          size={8}
          className="justify-end"
          onClick={event => event.stopPropagation()}
          onMouseDown={event => event.stopPropagation()}
        >
          <Tooltip title="编辑用例">
            <ActionButton
              operation="edit"
              iconOnly
              disabled={!canWrite}
              aria-label={`编辑 ${item.name}`}
              onClick={() => onOpen(item.caseId)}
            />
          </Tooltip>
          <Popconfirm
            title="删除 UI 用例？"
            description="同时删除覆盖绑定、测试集引用和关联运行记录。"
            okText="确认删除"
            cancelText="取消"
            okButtonProps={{ danger: true }}
            disabled={!canWrite}
            onConfirm={() => onDelete(item.caseId)}
          >
            <Tooltip title="删除用例">
              <ActionButton
                operation="delete"
                iconOnly
                disabled={!canWrite}
                aria-label={`删除 ${item.name}`}
              />
            </Tooltip>
          </Popconfirm>
        </Space>
      ),
    },
  ]
}
