import type { ApiCaseFormValues } from '@/features/api-automation/utils/apiCaseEditor'
import {
  buildApiCaseUpdatePayload,
  buildCaseFormValues,
  mergeApiCaseWithFormValues,
  serializeCaseValues,
} from '@/features/api-automation/utils/apiCaseEditor'
import { expect, it } from 'vitest'

const values: ApiCaseFormValues = {
  name: '上传文件',
  method: 'POST',
  path: '/upload',
  bodyType: 'multipart',
  bodyJson: '{"remark":"hello"}',
  files: [
    {
      field: 'file',
      fileId: 'file-1',
      filename: 'payload.bin',
      contentType: 'application/octet-stream',
      size: 3,
    },
  ],
}

it('serializeCaseValues only submits file binding fields', () => {
  expect(serializeCaseValues(values).files).toEqual([
    { field: 'file', fileId: 'file-1' },
  ])
})

it('update payload includes files only when the binding changes', () => {
  const apiCase = {
    caseId: 'case-1',
    name: '上传文件',
    method: 'POST' as const,
    urlTemplate: '/upload',
    bodyType: 'multipart' as const,
    bodyJson: '{"remark":"hello"}',
    files: [
      {
        field: 'file',
        fileId: 'file-1',
        filename: 'payload.bin',
        contentType: 'application/octet-stream',
        size: 3,
      },
    ],
  }

  expect(buildApiCaseUpdatePayload(apiCase, values).files).toBeUndefined()
  expect(
    buildApiCaseUpdatePayload(apiCase, {
      ...values,
      files: [{ field: 'file', fileId: 'file-2' }],
    }).files,
  ).toEqual([{ field: 'file', fileId: 'file-2' }])
})

it('form values keep files and merged cases carry the binding', () => {
  const restored = buildCaseFormValues({
    caseId: 'case-1',
    name: '上传文件',
    method: 'POST',
    urlTemplate: '/upload',
    bodyType: 'multipart',
    bodyJson: '{}',
    files: [
      {
        field: 'file',
        fileId: 'file-1',
        filename: 'payload.bin',
        contentType: 'application/octet-stream',
        size: 3,
        sha256: 'a'.repeat(64),
      },
    ],
  })

  expect(restored.files?.[0]).toMatchObject(values.files![0])
  expect(restored.files?.[0].sha256).toBe('a'.repeat(64))
  expect(mergeApiCaseWithFormValues(undefined, values).files).toEqual(values.files)
})
