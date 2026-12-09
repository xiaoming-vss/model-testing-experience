import { downloadStoredFile } from '@/shared/api/files'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { api, listItems } from '@/services/api'
import { saveBlob } from '@/shared/utils/download'
import { message } from '@/shared/utils/feedback'
import { getErrorMessage } from '@/utils/format'
import { invalidateBug } from '../utils/invalidateBug'
import type { Bug, BugAction } from '../types'
import { isBugOnlyProject, useProjectAccess } from '@/domain/projects/hooks/useProjectAccess'
import { DELETED_ACCOUNT_LABEL } from '@/shared/components/UserReference/UserReference'
import { useBugScope } from './useBugScope'

export function useBugDetail() {
  const { bugId = '' } = useParams()
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()
  const queryClient = useQueryClient()
  const editQueryRequested = searchParams.get('edit') === '1'

  const [transitionAction, setTransitionAction] = useState<BugAction | null>(null)
  const [transferOpen, setTransferOpen] = useState(false)
  const [editOpen, setEditOpen] = useState(editQueryRequested)
  const [editSessionId, setEditSessionId] = useState(0)
  const editSessionRef = useRef({ sessionId: 0, mounted: true })
  const [comment, setComment] = useState('')

  useEffect(() => {
    editSessionRef.current.mounted = true
    return () => {
      editSessionRef.current.mounted = false
      editSessionRef.current.sessionId += 1
    }
  }, [])

  useEffect(() => {
    const nextSessionId = editSessionRef.current.sessionId + 1
    editSessionRef.current = { sessionId: nextSessionId, mounted: true }
    setEditSessionId(nextSessionId)
    setEditOpen(editQueryRequested)
  }, [bugId, editQueryRequested])

  function openEdit() {
    const nextSessionId = editSessionRef.current.sessionId + 1
    editSessionRef.current = { sessionId: nextSessionId, mounted: true }
    setEditSessionId(nextSessionId)
    setEditOpen(true)
  }

  function closeEdit(expectedSessionId?: number) {
    const current = editSessionRef.current
    if (!current.mounted) return
    if (expectedSessionId !== undefined && current.sessionId !== expectedSessionId) return
    setEditOpen(false)
    if (searchParams.has('edit')) {
      const next = new URLSearchParams(searchParams)
      next.delete('edit')
      setSearchParams(next, { replace: true })
    }
  }

  const bugQuery = useQuery({
    queryKey: ['bug', bugId],
    queryFn: () => api.getBug(bugId),
    enabled: Boolean(bugId),
  })
  const bug: Bug | null = bugQuery.data ?? null

  const activitiesQuery = useQuery({
    queryKey: ['bugActivities', bugId],
    queryFn: () => api.getBugActivities(bugId),
    enabled: Boolean(bugId),
  })
  const activities = listItems(activitiesQuery.data)
  const statusChanges = useMemo(
    () => activities.filter((item) => item.kind === 'status_change'),
    [activities],
  )
  const dynamics = useMemo(
    () => activities.filter((item) => item.kind !== 'status_change'),
    [activities],
  )

  // 权限查询只有一处定义：与路由守卫共用 useProjectAccess 的缓存条目与选项。
  const access = useProjectAccess(bug?.projectId)
  const project = access.project
  const bugOnly = isBugOnlyProject(access.error ? undefined : project)
  const canRead = access.can('read')
  const canHandle = access.can('bug_handle')
  const canWrite = access.can('write')
  const bugScope = useBugScope(bug?.projectId, bugOnly)
  const projectMembersQuery = useQuery({
    queryKey: ['projectMembers', bug?.projectId],
    queryFn: () => api.getProjectMembers(bug!.projectId),
    enabled: Boolean(bug?.projectId) && canRead,
  })
  const membersQuery = bugOnly ? { ...bugScope.optionsQuery, data: bugScope.members } : projectMembersQuery
  const memberNameMap = useMemo(() => {
    const map = new Map<string, string>()
    listItems(membersQuery.data).forEach((member) => map.set(member.userId, member.name))
    return map
  }, [membersQuery.data])
  const resolveUserName = (userId: string) =>
    memberNameMap.get(userId) ?? (membersQuery.data ? DELETED_ACCOUNT_LABEL : userId)

  const sprintNameMap = useQuery({
    queryKey: ['sprints', bug?.projectId],
    queryFn: () => api.getSprints(bug!.projectId),
    enabled: Boolean(bug?.projectId) && canRead,
  })
  const sprintNames = useMemo(() => {
    const map = new Map<string, string>()
    const sprints = bugOnly ? bugScope.sprints : listItems(sprintNameMap.data)
    sprints.forEach((sprint) => {
      if (sprint.sprintId) map.set(sprint.sprintId, sprint.name)
    })
    return map
  }, [sprintNameMap.data, bugOnly, bugScope.sprints])

  const commentMutation = useMutation({
    mutationFn: () => api.commentBug(bugId, comment.trim()),
    onSuccess: () => {
      message.success('评论已发送')
      setComment('')
      void invalidateBug(queryClient, bugId)
    },
    onError: (error) => message.error(getErrorMessage(error)),
  })

  async function downloadAttachment(fileId: string, filename: string) {
    try {
      const { blob } = await downloadStoredFile(fileId)
      saveBlob(blob, filename)
    } catch (error) {
      message.error(getErrorMessage(error))
    }
  }

  return { navigate, bugQuery, bug, activitiesQuery, statusChanges, dynamics, resolveUserName,
    sprintNames, project, canRead, canWrite, canHandle, comment, setComment, commentMutation, downloadAttachment,
    transitionAction, setTransitionAction, transferOpen, setTransferOpen, editOpen, editSessionId, openEdit, closeEdit }
}
