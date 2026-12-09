import { QueryClient } from '@tanstack/react-query'
import { describe, expect, it } from 'vitest'
import { deferred } from '@/test/deferred'
import {
  interfaceTargetKey,
  isConfirmedSnapshotPendingApply,
  isNewerOrEqualVersion,
  isStaleVersion,
  matchesForeignPendingWrite,
  mergeAppliedVersion,
  pickNewerInterfaceSnapshot,
  serializeInterfaceWrite,
} from './interfaceWriteCoordinator'
import type { ApiInterface } from '../types'

describe('interfaceWriteCoordinator', () => {
  it('serializes writes for the same project and interface while allowing other interfaces in parallel', async () => {
    const client = new QueryClient()
    const keyA = interfaceTargetKey('project-1', 'api-1')
    const keyB = interfaceTargetKey('project-1', 'api-2')
    const firstA = deferred<string>()
    const secondA = deferred<string>()
    const firstB = deferred<string>()
    const events: string[] = []

    const p1 = serializeInterfaceWrite(client, keyA, async () => {
      events.push('start:A1')
      const result = await firstA.promise
      events.push('end:A1')
      return result
    })
    const p2 = serializeInterfaceWrite(client, keyA, async () => {
      events.push('start:A2')
      const result = await secondA.promise
      events.push('end:A2')
      return result
    })
    const pB = serializeInterfaceWrite(client, keyB, async () => {
      events.push('start:B1')
      const result = await firstB.promise
      events.push('end:B1')
      return result
    })

    await Promise.resolve()
    // A1 and B1 start immediately; A2 waits for A1 so an older PATCH cannot land after A2.
    expect(events).toEqual(['start:A1', 'start:B1'])

    // Even if A2's underlying promise is resolved early, A2 must not start until A1 finishes.
    secondA.resolve('a2')
    firstB.resolve('b1')
    expect(await pB).toBe('b1')
    expect(events).toEqual(['start:A1', 'start:B1', 'end:B1'])

    firstA.resolve('a1')
    expect(await Promise.all([p1, p2])).toEqual(['a1', 'a2'])
    expect(events).toEqual(['start:A1', 'start:B1', 'end:B1', 'end:A1', 'start:A2', 'end:A2'])
  })

  it('continues the per-interface queue after a rejected write', async () => {
    const client = new QueryClient()
    const keyA = interfaceTargetKey('project-1', 'api-1')
    const events: string[] = []

    const p1 = serializeInterfaceWrite(client, keyA, async () => {
      events.push('start:fail')
      throw new Error('boom')
    })
    const p2 = serializeInterfaceWrite(client, keyA, async () => {
      events.push('start:next')
      return 'ok'
    })

    await expect(p1).rejects.toThrow('boom')
    expect(await p2).toBe('ok')
    expect(events).toEqual(['start:fail', 'start:next'])
  })

  it('compares and merges interface versions monotonically', () => {
    const v3 = { interfaceId: 'api-1', version: 3 } as ApiInterface
    const v4 = { interfaceId: 'api-1', version: 4 } as ApiInterface
    expect(isNewerOrEqualVersion(v4, v3)).toBe(true)
    expect(isNewerOrEqualVersion(v3, v4)).toBe(false)
    expect(pickNewerInterfaceSnapshot(v3, v4)).toBe(v4)
    expect(pickNewerInterfaceSnapshot(v4, v3)).toBe(v4)
    expect(isStaleVersion(3, 4)).toBe(true)
    expect(isStaleVersion(4, 4)).toBe(false)
    expect(mergeAppliedVersion(4, 3)).toBe(4)
    expect(mergeAppliedVersion(3, 4)).toBe(4)
    expect(mergeAppliedVersion(null, 3)).toBe(3)
  })

  it('distinguishes same-session saves from cross-session or cross-mount pending writes', () => {
    const saveVars = {
      kind: 'update' as const,
      saveId: 1,
      mountId: 1,
      routeKey: 'project-1:api-1',
      projectId: 'project-1',
      sessionId: 1,
      editVersion: 1,
      interfaceId: 'api-1',
      payload: {} as never,
    }
    expect(
      matchesForeignPendingWrite('save', saveVars, {
        isCreate: false,
        routeKey: 'project-1:api-1',
        mountId: 1,
        sessionId: 1,
        projectId: 'project-1',
        interfaceId: 'api-1',
      }),
    ).toBe(false)
    expect(
      matchesForeignPendingWrite('save', saveVars, {
        isCreate: false,
        routeKey: 'project-1:api-1',
        mountId: 1,
        sessionId: 3,
        projectId: 'project-1',
        interfaceId: 'api-1',
      }),
    ).toBe(true)
    expect(
      matchesForeignPendingWrite('save', saveVars, {
        isCreate: false,
        routeKey: 'project-1:api-1',
        mountId: 2,
        sessionId: 1,
        projectId: 'project-1',
        interfaceId: 'api-1',
      }),
    ).toBe(true)
    expect(
      matchesForeignPendingWrite('save', saveVars, {
        isCreate: false,
        routeKey: 'project-1:api-2',
        mountId: 1,
        sessionId: 2,
        projectId: 'project-1',
        interfaceId: 'api-2',
      }),
    ).toBe(false)
  })

  it('keeps draft locked between cache confirmation and draft application, without blocking dirty same-session edits', () => {
    const v2 = { interfaceId: 'api-1', version: 2, name: 'N0' } as ApiInterface
    const v3 = { interfaceId: 'api-1', version: 3, name: 'N1' } as ApiInterface

    // Cache already has v3 while the session has only applied v2: must stay locked.
    expect(
      isConfirmedSnapshotPendingApply({
        isCreate: false,
        dirty: false,
        interfaceId: 'api-1',
        confirmedSnapshot: v3,
        appliedSnapshot: v2,
      }),
    ).toBe(true)

    // Once v3 is applied to draft, lock clears.
    expect(
      isConfirmedSnapshotPendingApply({
        isCreate: false,
        dirty: false,
        interfaceId: 'api-1',
        confirmedSnapshot: v3,
        appliedSnapshot: v3,
      }),
    ).toBe(false)

    // Same-session continuous editing (dirty=true) is never blocked.
    expect(
      isConfirmedSnapshotPendingApply({
        isCreate: false,
        dirty: true,
        interfaceId: 'api-1',
        confirmedSnapshot: v3,
        appliedSnapshot: v2,
      }),
    ).toBe(false)

    // A stale older snapshot cannot re-lock a newer applied snapshot.
    expect(
      isConfirmedSnapshotPendingApply({
        isCreate: false,
        dirty: false,
        interfaceId: 'api-1',
        confirmedSnapshot: v2,
        appliedSnapshot: v3,
      }),
    ).toBe(false)
  })
})
