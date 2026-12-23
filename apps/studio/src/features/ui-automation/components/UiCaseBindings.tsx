import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Alert, Button, Input, Popconfirm, Select } from 'antd'
import { CaseReferencePicker } from '@/domain/cases/components/CaseReferencePicker'
import { refreshCoverage } from '@/domain/cases/utils/refreshCoverage'
import { api } from '@/services/api'
import { message } from '@/shared/utils/feedback'
import { getErrorMessage } from '@/utils/format'
import type { UiTestCase, UiCaseFunctionLinkView, UiCoverage } from '../types'

function Binding({ link, disabled, submit }: {
  link: UiCaseFunctionLinkView
  disabled: boolean
  submit: (action: () => Promise<unknown>) => void
}) {
  const { uiCaseId, linkId } = link
  const [limitations, setLimitations] = useState(link.limitations)
  return <div className="grid gap-2 border-b border-[var(--srf-divider)] py-3">
    <strong>{link.functionCaseTitle}</strong>
    <span>{[link.functionCaseModule, link.requirementName, link.source === 'generated' ? '自动生成' : '手工绑定'].filter(Boolean).join(' · ')}</span>
    {link.needsReview && <Alert type="warning" title={link.reviewReason} action={
      <Button disabled={disabled} size="small" onClick={() => submit(() => api.reviewUiCaseFunctionLink(uiCaseId, linkId))}>确认已复核</Button>
    } />}
    <Input.TextArea disabled={disabled} aria-label="覆盖限制" maxLength={1000} value={limitations} placeholder="覆盖限制"
      onChange={event => setLimitations(event.target.value)} />
    <div className="flex flex-wrap items-center gap-2 pt-1">
      <Select<UiCoverage> aria-label="覆盖程度" disabled={disabled} value={link.coverage}
        options={[{ value: 'full', label: '完全覆盖' }, { value: 'partial', label: '部分覆盖' }]}
        onChange={coverage => submit(() => api.updateUiCaseFunctionLink(uiCaseId, linkId, { coverage, limitations }))} />
      <Button disabled={disabled || limitations === link.limitations} onClick={() => submit(() => api.updateUiCaseFunctionLink(uiCaseId, linkId, { limitations }))}>保存限制</Button>
      <Popconfirm title="确认解除绑定？" onConfirm={() => submit(() => api.deleteUiCaseFunctionLink(uiCaseId, linkId))}>
        <Button disabled={disabled} danger type="text">解绑</Button>
      </Popconfirm>
    </div>
  </div>
}

export function UiCaseBindings({ item, canWrite }: { item: UiTestCase; canWrite: boolean }) {
  const [open, setOpen] = useState(false)
  const client = useQueryClient()
  const change = useMutation({
    mutationFn: (action: () => Promise<unknown>) => action(),
    onError: error => message.error(getErrorMessage(error)),
    onSuccess: async () => { setOpen(false); await refreshCoverage(client) },
  })
  return <section>
    <div className="flex flex-wrap items-center justify-between gap-2 pb-1">
      <strong>功能用例覆盖（{item.functionLinks.length}）</strong>
      <Button disabled={!canWrite || change.isPending} onClick={() => setOpen(true)}>绑定功能用例</Button>
    </div>
    {item.functionLinks.map(link => <Binding key={link.linkId + link.limitations} link={link} disabled={!canWrite || change.isPending} submit={change.mutate} />)}
    {open && <CaseReferencePicker projectId={item.projectId} target="function" excluded={item.functionLinks.map(link => link.functionCaseId)}
      pending={change.isPending} onClose={() => setOpen(false)}
      onConfirm={([functionCaseId], coverage, limitations) => change.mutate(() => api.addUiCaseFunctionLink(item.caseId, { functionCaseId, coverage, limitations }))} />}
  </section>
}
