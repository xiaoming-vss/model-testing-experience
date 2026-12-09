import type { QueryClient } from '@tanstack/react-query'
import type { ApiInterface, CreateApiInterfacePayload } from '../types'

export const INTERFACE_MUTATION_PREFIX = ['interfaceLibrary'] as const
export const INTERFACE_SAVE_MUTATION_KEY = ['interfaceLibrary', 'save'] as const
export const INTERFACE_DELETE_MUTATION_KEY = ['interfaceLibrary', 'delete'] as const

export type InterfaceEditSession = {
  routeKey: string
  sessionId: number
  editVersion: number
  dirty: boolean
  mounted: boolean
  appliedVersion: number | null
  appliedSnapshot: ApiInterface | null
}

export type SaveInterfaceVariables =
  | {
      kind: 'create'
      saveId: number
      mountId: number
      routeKey: string
      projectId: string
      sessionId: number
      editVersion: number
      softwareRepositoryId: string
      payload: CreateApiInterfacePayload
    }
  | {
      kind: 'update'
      saveId: number
      mountId: number
      routeKey: string
      projectId: string
      sessionId: number
      editVersion: number
      interfaceId: string
      payload: CreateApiInterfacePayload
    }

export type DeleteInterfaceVariables = {
  mountId: number
  routeKey: string
  projectId: string
  sessionId: number
  interfaceId: string
}

const writeQueuesByClient = new WeakMap<QueryClient, Map<string, Promise<unknown>>>()

export function interfaceTargetKey(projectId: string, interfaceId: string) {
  return `${projectId}:${interfaceId}`
}

export function isNewerOrEqualVersion(next: ApiInterface, current?: ApiInterface | null) {
  if (!current) return true
  if (typeof next.version !== 'number' || typeof current.version !== 'number') return true
  return next.version >= current.version
}

export function pickNewerInterfaceSnapshot(
  incoming: ApiInterface,
  current?: ApiInterface | null,
): ApiInterface {
  if (!current || current.interfaceId !== incoming.interfaceId) return incoming
  return isNewerOrEqualVersion(incoming, current) ? incoming : current
}

/**
 * 判断共享缓存已有更新（或同版本新对象）的确认快照，但当前编辑会话尚未将该快照应用到草稿。
 * 命中时必须继续锁定草稿输入与所有保存入口，防止 mutation 刚结束而草稿尚未同步时提交旧载荷。
 */
export function isConfirmedSnapshotPendingApply({
  isCreate,
  dirty,
  interfaceId,
  confirmedSnapshot,
  appliedSnapshot,
}: {
  isCreate: boolean
  dirty: boolean
  interfaceId: string | undefined
  confirmedSnapshot: ApiInterface | undefined
  appliedSnapshot: ApiInterface | null
}) {
  if (isCreate || dirty || !interfaceId || !confirmedSnapshot) return false
  if (confirmedSnapshot.interfaceId !== interfaceId) return false
  if (appliedSnapshot === confirmedSnapshot) return false
  if (!appliedSnapshot || appliedSnapshot.interfaceId !== interfaceId) return true
  return isNewerOrEqualVersion(confirmedSnapshot, appliedSnapshot)
}

export function isStaleVersion(version: number | undefined, appliedVersion: number | null) {
  return typeof version === 'number' && appliedVersion !== null && version < appliedVersion
}

export function mergeAppliedVersion(current: number | null, incoming: number | undefined) {
  if (typeof incoming !== 'number') return current
  return current === null ? incoming : Math.max(current, incoming)
}

/**
 * 按 QueryClient + (projectId, interfaceId) 串行执行写请求，避免同接口跨会话并发写按到达顺序互相覆盖；
 * 不同接口使用独立队列键，互不阻塞。
 */
export function serializeInterfaceWrite<T>(
  queryClient: QueryClient,
  targetKey: string,
  task: () => Promise<T>,
): Promise<T> {
  let queues = writeQueuesByClient.get(queryClient)
  if (!queues) {
    queues = new Map<string, Promise<unknown>>()
    writeQueuesByClient.set(queryClient, queues)
  }
  const previous = queues.get(targetKey)
  const run = previous ? previous.then(task) : Promise.resolve().then(task)
  const settled = run.then(
    () => undefined,
    () => undefined,
  )
  queues.set(targetKey, settled)
  void settled.finally(() => {
    if (queues.get(targetKey) === settled) {
      queues.delete(targetKey)
    }
  })
  return run
}

function isSaveVariables(value: unknown): value is SaveInterfaceVariables {
  return Boolean(value && typeof value === 'object' && 'kind' in value && 'projectId' in value)
}

function isDeleteVariables(value: unknown): value is DeleteInterfaceVariables {
  return Boolean(
    value &&
      typeof value === 'object' &&
      !('kind' in value) &&
      'projectId' in value &&
      'interfaceId' in value,
  )
}

export function matchesPendingSave(
  variables: unknown,
  context: {
    isCreate: boolean
    routeKey: string
    mountId?: number
    sessionId: number
    projectId: string
    interfaceId?: string
  },
) {
  if (!isSaveVariables(variables)) return false
  if (context.isCreate) {
    return (
      variables.kind === 'create' &&
      variables.routeKey === context.routeKey &&
      (context.mountId === undefined || variables.mountId === context.mountId) &&
      variables.sessionId === context.sessionId
    )
  }
  return (
    variables.kind === 'update' &&
    Boolean(context.interfaceId) &&
    variables.projectId === context.projectId &&
    variables.interfaceId === context.interfaceId
  )
}

export function matchesPendingDelete(
  variables: unknown,
  context: {
    isCreate: boolean
    projectId: string
    interfaceId?: string
  },
) {
  if (context.isCreate || !context.interfaceId || !isDeleteVariables(variables)) return false
  return variables.projectId === context.projectId && variables.interfaceId === context.interfaceId
}

/**
 * 判断是否存在来自上一编辑会话（或另一挂载实例）的同接口在途写操作，或任意在途删除。
 * 命中时应锁定新会话的草稿输入，等待确认快照落到缓存并回写表单后再开放编辑。
 */
export function matchesForeignPendingWrite(
  kind: unknown,
  variables: unknown,
  context: {
    isCreate: boolean
    routeKey: string
    mountId: number
    sessionId: number
    projectId: string
    interfaceId?: string
  },
) {
  if (context.isCreate || !context.interfaceId) return false
  if (kind === 'delete') return matchesPendingDelete(variables, context)
  if (kind !== 'save' || !isSaveVariables(variables) || variables.kind !== 'update') return false
  if (variables.projectId !== context.projectId || variables.interfaceId !== context.interfaceId) {
    return false
  }
  return variables.mountId !== context.mountId || variables.sessionId !== context.sessionId
}

export function hasPendingInterfaceWrite(
  queryClient: QueryClient,
  context: {
    isCreate: boolean
    routeKey: string
    mountId?: number
    sessionId: number
    projectId: string
    interfaceId?: string
  },
) {
  const pending = queryClient
    .getMutationCache()
    .findAll({ mutationKey: INTERFACE_MUTATION_PREFIX, status: 'pending' })
  return pending.some(mutation => {
    const key = mutation.options.mutationKey
    const variables = mutation.state.variables
    if (key?.[1] === 'save') return matchesPendingSave(variables, context)
    if (key?.[1] === 'delete') return matchesPendingDelete(variables, context)
    return false
  })
}
