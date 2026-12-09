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
}

export type SaveInterfaceVariables =
  | {
      kind: 'create'
      saveId: number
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
      routeKey: string
      projectId: string
      sessionId: number
      editVersion: number
      interfaceId: string
      payload: CreateApiInterfacePayload
    }

export type DeleteInterfaceVariables = {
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

export function hasPendingInterfaceWrite(
  queryClient: QueryClient,
  context: {
    isCreate: boolean
    routeKey: string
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
