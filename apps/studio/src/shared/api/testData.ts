import { request } from './request'

export type TestDataVersion = {
  fileId: string
  filename: string
  contentType: string
  size: number
  number: number
  uploadedAt: string
}

export type TestDataAsset = {
  assetId: string
  name: string
  latest: TestDataVersion
}

export type TestDataReference = {
  domain: 'api' | 'ui' | 'perf'
  caseId: string
  caseName: string
  suiteId?: string | null
  location: string
  version: number
}

export type TestDataDetail = TestDataAsset & {
  versions: TestDataVersion[]
  references: TestDataReference[]
}

const collection = (projectId: string) => `/v1/projects/${encodeURIComponent(projectId)}/test-data`

export const testDataKeys = {
  project: (projectId: string) => ['testData', projectId] as const,
  list: (projectId: string, search: string, page: number, pageSize: number) => ['testData', projectId, 'list', search, page, pageSize] as const,
  asset: (projectId: string, assetId: string) => ['testData', projectId, 'asset', assetId] as const,
}

export function listTestData(projectId: string, search: string, page: number, pageSize: number) {
  const query = new URLSearchParams({ search, page: String(page), pageSize: String(pageSize) })
  return request<{ items: TestDataAsset[]; total: number }>(`${collection(projectId)}?${query}`)
}

export function getTestData(projectId: string, assetId: string) {
  return request<TestDataDetail>(`${collection(projectId)}/${encodeURIComponent(assetId)}`)
}

export function publishTestData(projectId: string, fileId: string, assetId?: string) {
  return request<{ assetId: string; version: TestDataVersion }>(collection(projectId), {
    method: 'POST', body: JSON.stringify({ fileId, assetId }),
  })
}
