import { BugDetailPanel } from './BugDetailPanel'
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, Button, InputNumber, Space, Typography } from 'antd'
import { SendOutlined, SyncOutlined } from '@ant-design/icons'
import { bugsApi } from '../api/bugs.api'
import type { BugAttachment, BugZentaoJob, BugZentaoPush, BugZentaoPushPayload, BugZentaoUpdatePayload } from '../types'
import { useBugZentaoStatus, type ZentaoSubmissionConfirmation } from '../hooks/useBugZentaoStatus'
import { isZentaoJobActive, sameBuilds, zentaoJobLabel } from '../utils/zentaoJobs'
import { message } from '@/shared/utils/feedback'
import { getErrorMessage } from '@/utils/format'
import { BugZentaoPullModal } from './BugZentaoPullModal'
import { BugZentaoPushModal } from './BugZentaoPushModal'
import { BugZentaoAttachmentRecovery } from './BugZentaoAttachmentRecovery'
import { useZentaoProjectTarget } from '@/features/base-services/api/useZentaoProjectTarget'

const labels: Record<BugZentaoPush['status'], string> = {
  not_pushed: '尚未推送', preparing: '正在核对目标', creating: '正在推送',
  succeeded: '已推送', failed: '推送失败', unknown: '结果待核对',
}

function usePushOptions({ bugId, projectId, open, canWrite, existing, executionId, storyId,
  setOpenedBuild, setAssignedTo }: {
  bugId: string; projectId?: string; open: boolean; canWrite: boolean; existing: boolean
  executionId?: number; storyId?: number
  setOpenedBuild: (value: string[]) => void; setAssignedTo: (value: string) => void
}) {
  const zentaoTarget = useZentaoProjectTarget(
    projectId ?? '',
    open && !existing,
    executionId ? String(executionId) : undefined,
  )
  const options = useQuery({
    queryKey: ['bugZentaoPushOptions', bugId, existing, executionId, storyId],
    queryFn: async () => {
      const target = !existing && executionId && storyId ? { executionId, storyId } : undefined
      const result = target
        ? await bugsApi.getBugZentaoPushOptions(bugId, target)
        : await bugsApi.getBugZentaoPushOptions(bugId)
      if (existing && result.current) {
        setOpenedBuild(result.current.openedBuild)
        setAssignedTo(result.current.assignedTo)
      }
      return result
    },
    enabled: open && canWrite,
    staleTime: 0,
    refetchOnWindowFocus: false,
  })
  return { zentaoTarget, options }
}

type FrozenPushSubmission =
  | { kind: 'fields'; bugId: string; payload: BugZentaoUpdatePayload; confirmation: ZentaoSubmissionConfirmation }
  | { kind: 'sync'; bugId: string; payload?: Partial<BugZentaoPushPayload>; confirmation: ZentaoSubmissionConfirmation }
  | { kind: 'noop'; snapshot: BugZentaoPush }

function ZentaoFollowUpAlerts({
  canWrite,
  retry,
  unverified,
  pending,
  disabled,
  onRetry,
}: {
  canWrite: boolean
  retry: { errorMessage: string } | null
  unverified: { message: string } | null
  pending: boolean
  disabled: boolean
  onRetry: () => void
}) {
  if (!canWrite) return null
  return (
    <>
      {retry && (
        <Alert
          type="warning"
          showIcon
          title="附件和正文图片续同步提交失败"
          description={retry.errorMessage}
          action={(
            <Button size="small" loading={pending} disabled={disabled} onClick={onRetry}>
              重试继续同步
            </Button>
          )}
        />
      )}
      {unverified && (
        <Alert
          type="warning"
          showIcon
          title="原字段修改任务结果待核对"
          description={unverified.message}
        />
      )}
    </>
  )
}

function createPushSubmission(params: {
  bugId: string
  existing: boolean
  fieldsChanged: boolean
  retrySync: boolean
  openedBuild: string[]
  assignedTo: string
  executionId?: number
  storyId?: number
  target: BugZentaoPush['target']
  current?: { remoteBugId: number; openedBuild: string[]; assignedTo: string } | null
  snapshot: BugZentaoPush
  beginConfirmation: (syncAfterFields: boolean) => ZentaoSubmissionConfirmation
}): FrozenPushSubmission {
  if (params.existing && params.fieldsChanged && params.current) {
    return {
      kind: 'fields',
      bugId: params.bugId,
      payload: {
        openedBuild: params.openedBuild,
        assignedTo: params.assignedTo,
        expectedTarget: params.target,
        expectedRemoteBugId: params.current.remoteBugId,
        expectedOpenedBuild: params.current.openedBuild,
        expectedAssignedTo: params.current.assignedTo,
      },
      confirmation: params.beginConfirmation(params.retrySync),
    }
  }
  if (!params.existing) {
    return {
      kind: 'sync',
      bugId: params.bugId,
      payload: {
        openedBuild: params.openedBuild,
        assignedTo: params.assignedTo,
        executionId: params.executionId,
        storyId: params.storyId,
        expectedTarget: params.target,
      },
      confirmation: params.beginConfirmation(false),
    }
  }
  if (params.retrySync) {
    return { kind: 'sync', bugId: params.bugId, confirmation: params.beginConfirmation(false) }
  }
  return { kind: 'noop', snapshot: params.snapshot }
}

export function BugZentaoPushPanel({ bugId, projectId, canWrite, attachments = [] }: {
  bugId: string; projectId?: string; canWrite: boolean; attachments?: BugAttachment[]
}) {
  const client = useQueryClient()
  const [open, setOpen] = useState(false)
  const [pullOpen, setPullOpen] = useState(false)
  const [remoteId, setRemoteId] = useState<number | null>(null)
  const [openedBuild, setOpenedBuild] = useState<string[]>(['trunk'])
  const [assignedTo, setAssignedTo] = useState('')
  const [executionId, setExecutionId] = useState<number>()
  const [storyId, setStoryId] = useState<number>()
  const queryKey = ['bugZentaoPush', bugId]
  const jobs = useBugZentaoStatus(bugId)
  const query = jobs.query
  const existing = query.data?.status === 'succeeded'
  const { zentaoTarget, options } = usePushOptions({
    bugId, projectId, open, canWrite, existing, executionId, storyId, setOpenedBuild, setAssignedTo,
  })
  const current = options.data?.current
  const targetSelected = Boolean(options.data?.target.execution && options.data?.target.story)
  const unchangedBuilds = existing && !!current && sameBuilds(openedBuild, current.openedBuild)
  const unchangedAssignee = existing && !!current && assignedTo === current.assignedTo
  const choicesValid = !!options.data && !options.isFetching && !options.error
    && openedBuild.length > 0
    && (unchangedBuilds || openedBuild.every((id) => options.data.builds.some((build) => build.id === id)))
    && (unchangedAssignee || !assignedTo || options.data.users.some((user) => user.account === assignedTo))
  const fieldsChanged = !!current && (assignedTo !== current.assignedTo
    || openedBuild.length !== current.openedBuild.length
    || openedBuild.some((id) => !current.openedBuild.includes(id)))
  const buildPushSubmission = () => createPushSubmission({
    bugId, existing, fieldsChanged, retrySync: !!retrySync, openedBuild, assignedTo,
    executionId, storyId, target: options.data!.target, current, snapshot: query.data!,
    beginConfirmation: jobs.beginConfirmation,
  })
  const saved = (result: BugZentaoPush | BugZentaoJob) => {
    if ('jobId' in result) {
      if (jobs.accepted(result, result.taskType === 'zentao_bug_fields_update' && !!retrySync)) setOpen(false)
      return
    }
    client.setQueryData(queryKey, result)
    setOpen(false)
    void client.invalidateQueries({ queryKey })
    void client.invalidateQueries({ queryKey: ['bugActivities', bugId] })
    if (result.status === 'succeeded' && [result.attachmentStatus, result.descriptionStatus].every((status) => !status || ['none', 'succeeded'].includes(status))) message.success(`已关联禅道 Bug #${result.remoteBugId}`)
    else message.error(result.errorMessage || labels[result.status])
  }
  const push = useMutation({
    mutationFn: async (submission: FrozenPushSubmission) => {
      if (submission.kind === 'fields') return jobs.submitFields(submission.payload, submission.bugId)
      if (submission.kind === 'sync') return jobs.submitSync(submission.payload, submission.bugId)
      return submission.snapshot
    },
    onSuccess: (result, submission) => {
      if ('jobId' in result && submission.kind !== 'noop') {
        if (jobs.accepted(result, submission.confirmation)) setOpen(false)
        return
      }
      saved(result)
    },
    onError: (error) => {
      message.error(getErrorMessage(error))
      void client.invalidateQueries({ queryKey })
      void options.refetch()
    },
  })
  const reconcile = useMutation({
    mutationFn: () => bugsApi.reconcileBugZentaoPush(bugId, remoteId!), onSuccess: saved,
    onError: (error) => message.error(getErrorMessage(error)),
  })
  const data = query.data
  const latestJob = data?.activeJob ?? data?.latestJob
  const jobBusy = isZentaoJobActive(latestJob)
  // 同步成功的常驻横幅与下方状态文字重复；仅展示进行中或异常的任务结果。
  const showJobAlert = latestJob && !(latestJob.jobStatus === 'succeeded' && latestJob.taskType === 'zentao_bug_sync')
  const attachmentIncomplete = data?.status === 'succeeded' && data.attachmentStatus && !['none', 'succeeded'].includes(data.attachmentStatus)
  const descriptionIncomplete = data?.status === 'succeeded' && data.descriptionStatus && !['none', 'succeeded'].includes(data.descriptionStatus)
  const retrySync = data?.status === 'succeeded' && (['pending', 'failed'].includes(data.attachmentStatus ?? '') || ['pending', 'failed', 'unknown'].includes(data.descriptionStatus ?? ''))
  const busy = push.isPending || reconcile.isPending || jobBusy || jobs.followUpPending
  const fieldBusy = ['preparing', 'updating'].includes(data?.fieldUpdateStatus ?? '')
  const canConfirm = canWrite && !busy && !fieldBusy && choicesValid
    && (existing ? !!current : targetSelected)
    && data?.ready
  return <BugDetailPanel>
    <h2 className="bug-panel-title mb-4 flex items-center gap-2 border-b border-[var(--srf-divider)] pb-3 text-[14px] font-semibold text-[var(--srf-text)]">禅道同步</h2>
    {query.error && <Alert showIcon type="error" title={getErrorMessage(query.error)}
      action={<Button onClick={() => query.refetch()}>重新加载</Button>} />}
    <Space orientation="vertical" size="middle" style={{ width: '100%' }}>
      {showJobAlert && <Alert showIcon
        type={isZentaoJobActive(latestJob) ? 'info' : latestJob.jobStatus === 'succeeded' ? 'success' : 'warning'}
        title={zentaoJobLabel(latestJob)} />}
      <Typography.Text>{descriptionIncomplete ? 'Bug 已创建，正文图片同步未完成' : attachmentIncomplete ? 'Bug 已创建，附件同步未完成' : data ? labels[data.status] : '加载同步信息中…'}
        {data?.remoteBugId ? ` · 禅道 Bug #${data.remoteBugId}` : ''}{data?.source === 'import' ? ' · 来源：禅道导入' : ''}</Typography.Text>
      {data?.reason && <Alert type="info" showIcon title={data.reason} />}
      {data?.errorMessage && <Alert type="warning" showIcon title={data.errorMessage} />}
      {data?.fieldUpdateError && <Alert type="warning" showIcon title={data.fieldUpdateError} />}
      <ZentaoFollowUpAlerts canWrite={canWrite} retry={jobs.followUpRetry} unverified={jobs.followUpUnverified}
        pending={jobs.followUpPending} disabled={busy || fieldBusy} onRetry={() => void jobs.retryFollowUp()} />
      {data?.attachmentStatus === 'unknown' && attachments.length > 0 && (
        <BugZentaoAttachmentRecovery bugId={bugId} attachments={attachments} busy={busy}
          canWrite={canWrite} onSaved={saved} />
      )}
      {data?.status === 'unknown' && <>
        <Alert type="warning" showIcon title="请先在禅道核对创建结果，勿重复创建。找到对应 Bug 后可填写编号完成关联。" />
        {canWrite && <Space wrap>
          <InputNumber min={1} precision={0} aria-label="待核对的禅道 Bug 编号" placeholder="禅道 Bug 编号"
            value={remoteId} onChange={setRemoteId} />
          <Button disabled={!remoteId || busy} loading={reconcile.isPending} onClick={() => reconcile.mutate()}>核对并关联</Button>
        </Space>}
      </>}
      {canWrite && data?.status === 'succeeded' && (
        <Button aria-label="从禅道同步" icon={<SyncOutlined />}
          disabled={jobBusy || fieldBusy}
          onClick={() => setPullOpen(true)}>
          从禅道同步
        </Button>
      )}
      {canWrite && data?.status !== 'unknown' && <Button
        aria-label={data?.status === 'failed' || retrySync ? '重试推送到禅道' : '推送到禅道'}
        icon={<SendOutlined />} loading={push.isPending || fieldBusy} disabled={(!existing && !data?.ready) || busy || fieldBusy}
        onClick={() => {
          setOpenedBuild(data?.openedBuild ?? ['trunk'])
          setAssignedTo(data?.assignedTo ?? '')
          setExecutionId(data?.target.execution)
          setStoryId(data?.target.story)
          setOpen(true)
        }}>
        {data?.status === 'failed' || retrySync ? '重试推送到禅道' : '推送到禅道'}
      </Button>}
    </Space>
    <BugZentaoPushModal open={open} data={data} busy={busy} pending={push.isPending}
      canConfirm={!!canConfirm} choicesValid={choicesValid} fieldsChanged={fieldsChanged}
      retrySync={!!retrySync} openedBuild={openedBuild} assignedTo={assignedTo}
      executionId={executionId} storyId={storyId}
      executionOptions={zentaoTarget.executionOptions.map(option => ({ ...option, value: Number(option.value) }))}
      storyOptions={zentaoTarget.storyOptions.map(option => ({ ...option, value: Number(option.value) }))}
      executionsLoading={zentaoTarget.executionsQuery.isLoading}
      storiesLoading={zentaoTarget.storiesQuery.isLoading}
      setExecutionId={(value) => { setExecutionId(value); setStoryId(undefined) }}
      setStoryId={setStoryId}
      setOpenedBuild={setOpenedBuild} setAssignedTo={setAssignedTo} setOpen={setOpen}
      onConfirm={() => push.mutate(buildPushSubmission())} options={options} />
    {data?.status === 'succeeded' && (
      <BugZentaoPullModal open={pullOpen} bugId={bugId} projectId={projectId}
        onClose={() => setPullOpen(false)} />
    )}
  </BugDetailPanel>
}
