import { FormBodyEditor } from './FormBodyEditor'
import { uploadStoredFile } from '@/shared/api/files'
import { TestDataPickerButton } from '@/shared/components/files/TestDataPicker'
import type { TestDataVersion } from '@/shared/api/testData'
import { message } from '@/shared/utils/feedback'
import {
  KV_BODY_CELL_CLASS,
  KV_EMPTY_CLASS,
  KV_EMPTY_HINT_CLASS,
  KV_EMPTY_ICON_CLASS,
  KV_EMPTY_TEXT_CLASS,
  KV_EMPTY_TITLE_CLASS,
  KV_HEAD_CELL_ACTION_CLASS,
  KV_HEAD_CELL_CLASS,
  KV_SECTION_HINT_CLASS,
  KV_TABLE_CLASS,
  KV_TABLE_WRAP_CLASS,
} from '@/shared/ui/keyValueTable'
import { getErrorMessage } from '@/utils/format'
import { DeleteOutlined, FileAddOutlined, PlusOutlined, UploadOutlined } from '@ant-design/icons'
import { Button, Form, Input, Tooltip, Upload } from 'antd'
import { useState } from 'react'

import type { ApiCaseFile } from '@/features/api-automation/types'

type Props = {
  projectId?: string
  disabled?: boolean
  value?: ApiCaseFile[]
  onChange?: (files: ApiCaseFile[]) => void
}

type FilePartRowProps = {
  projectId?: string
  item: ApiCaseFile
  index: number
  disabled: boolean
  uploading: boolean
  uploadDisabled: boolean
  onFieldChange: (index: number, field: string) => void
  onUpload: (index: number, file: File) => void
  onSelect: (index: number, file: TestDataVersion) => void
  onRemove: (index: number) => void
}

const MAX_FILE_PARTS = 10

function FilePartRow({
  projectId,
  item,
  index,
  disabled,
  uploading,
  uploadDisabled,
  onFieldChange,
  onUpload,
  onSelect,
  onRemove,
}: FilePartRowProps) {
  return (
    <tr>
      <td className={KV_BODY_CELL_CLASS}>
        <Input
          value={item.field}
          placeholder="例如：file"
          aria-label={`文件字段名${index + 1}`}
          disabled={disabled}
          onChange={(event) => onFieldChange(index, event.target.value)}
        />
      </td>
      <td className={KV_BODY_CELL_CLASS}>
        {item.fileId ? (
          <span className="api-multipart-file-name block min-w-0 overflow-hidden text-ellipsis whitespace-nowrap text-[12px]">
            {item.filename || item.fileId}
            {item.testDataVersion ? ` · v${item.testDataVersion}` : ''}
          </span>
        ) : (
          <span className="text-[12px] text-[var(--app-status-warning-text)]">待绑定测试文件</span>
        )}
      </td>
      <td className={KV_BODY_CELL_CLASS}>
        <div className="flex flex-wrap items-center justify-end gap-1">
          <TestDataPickerButton projectId={projectId ?? ''} currentFileId={item.fileId}
            disabled={uploadDisabled} onSelect={file => onSelect(index, file)} />
          <Upload
            showUploadList={false}
            beforeUpload={(file) => {
              onUpload(index, file)
              return false
            }}
            disabled={uploadDisabled}
          >
            <Button
              size="small"
              icon={<UploadOutlined />}
              loading={uploading}
              disabled={uploadDisabled}
            >
              {item.fileId ? '替换' : '选择文件'}
            </Button>
          </Upload>
          <Tooltip title="删除文件字段">
            <Button
              type="text"
              size="small"
              danger
              icon={<DeleteOutlined />}
              aria-label={`删除文件字段${index + 1}`}
              disabled={disabled}
              onClick={() => onRemove(index)}
            />
          </Tooltip>
        </div>
      </td>
    </tr>
  )
}

/** multipart 请求体：文本字段继续存 bodyJson，文件部件存 files。 */
export function MultipartBodyEditor({
  projectId,
  disabled = false,
  value,
  onChange,
}: Props) {
  const files = value ?? []
  const [uploadingIndex, setUploadingIndex] = useState<number | null>(null)

  async function upload(index: number, file: File) {
    if (!projectId) {
      message.error('当前页面缺少项目信息，无法上传测试文件')
      return
    }
    setUploadingIndex(index)
    try {
      const fileId = await uploadStoredFile(projectId, file, 'api_case_file')
      const current = files[index] ?? { field: 'file', fileId: '' }
      onChange?.(files.map((item, itemIndex) => itemIndex === index
        ? {
            ...current,
            field: current.field.trim() || 'file',
            fileId,
            filename: file.name,
            contentType: file.type || 'application/octet-stream',
            size: file.size,
            testDataVersion: undefined,
          }
        : item))
      message.success('测试文件已上传，保存用例后生效')
    } catch (error) {
      message.error(getErrorMessage(error))
    } finally {
      setUploadingIndex(null)
    }
  }

  return (
    <div className="api-multipart-body flex min-w-0 flex-col gap-4 px-4 py-3">
      <section className="flex flex-col min-w-0">
        <p className={KV_SECTION_HINT_CLASS}>
          文本字段按下表提交；文件字段从下方选择本地文件，保存后绑定到本用例。
        </p>
        <Form.Item
          name="bodyJson"
          style={{ marginBottom: 0 }}
          validateTrigger={['onChange', 'onBlur']}
          rules={[{
            validator: async (_, value) => {
              if (!value?.trim()) return
              let parsed: unknown
              try {
                parsed = JSON.parse(value)
              } catch {
                throw new Error('multipart 文本字段必须是合法 JSON 对象')
              }
              if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
                throw new Error('multipart 文本字段必须是 JSON 对象')
              }
            },
          }]}
        >
          <FormBodyEditor />
        </Form.Item>
      </section>

      <section className="flex flex-col min-w-0">
        <div className="mb-1 flex items-center gap-1.5 text-[11px] font-semibold text-[var(--srf-text-secondary)]">
          <FileAddOutlined aria-hidden />
          文件字段
        </div>
        {files.length ? (
          <div className={KV_TABLE_WRAP_CLASS}>
            <table className={`api-multipart-table ${KV_TABLE_CLASS}`}>
              <thead>
                <tr>
                  <th className={KV_HEAD_CELL_CLASS}>字段名</th>
                  <th className={KV_HEAD_CELL_CLASS}>测试文件</th>
                  <th className={KV_HEAD_CELL_ACTION_CLASS} />
                </tr>
              </thead>
              <tbody>
                {files.map((item, index) => (
                  <FilePartRow
                    key={`${item.fileId || 'draft'}-${index}`}
                    item={item}
                    projectId={projectId}
                    index={index}
                    disabled={disabled || uploadingIndex !== null}
                    uploading={uploadingIndex === index}
                    uploadDisabled={disabled || uploadingIndex !== null}
                    onFieldChange={(rowIndex, field) => onChange?.(files.map((row, itemIndex) => (
                      itemIndex === rowIndex ? { ...row, field } : row
                    )))}
                    onUpload={upload}
                    onSelect={(rowIndex, file) => onChange?.(files.map((row, itemIndex) => (
                      itemIndex === rowIndex ? {
                        ...row, fileId: file.fileId, filename: file.filename, contentType: file.contentType,
                        size: file.size, testDataVersion: file.number,
                      } : row
                    )))}
                    onRemove={(rowIndex) => onChange?.(files.filter((_, itemIndex) => itemIndex !== rowIndex))}
                  />
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className={KV_EMPTY_CLASS}>
            <FileAddOutlined className={KV_EMPTY_ICON_CLASS} aria-hidden />
            <div className={KV_EMPTY_TEXT_CLASS}>
              <strong className={KV_EMPTY_TITLE_CLASS}>还没有文件字段</strong>
              <span className={KV_EMPTY_HINT_CLASS}>点击下方按钮添加，用于上传接口的文件参数。</span>
            </div>
          </div>
        )}
        <Button
          className="mt-2 w-full"
          type="dashed"
          icon={<PlusOutlined />}
          disabled={disabled || uploadingIndex !== null || files.length >= MAX_FILE_PARTS}
          onClick={() => onChange?.([...files, { field: 'file', fileId: '' }])}
        >
          添加文件字段
        </Button>
      </section>
    </div>
  )
}
