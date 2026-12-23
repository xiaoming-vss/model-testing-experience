import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { ProjectActionButton } from '@/domain/projects/components/ProjectActionButton'
import { CaseReferencePicker } from '@/domain/cases/components/CaseReferencePicker'
import { refreshCoverage } from '@/domain/cases/utils/refreshCoverage'
import { api, type FunctionCaseLibraryItem } from '@/services/api'
import { message } from '@/shared/utils/feedback'
import { getErrorMessage } from '@/utils/format'

const labels = { full: '完全覆盖', partial: '部分覆盖', none: '未覆盖' }
const tones = { full: 'green', partial: 'amber', none: 'slate' }

export function CoverageLinks({ item, detail }: { item: FunctionCaseLibraryItem; detail?: boolean }) {
  const status = item.uiCoverage?.status ?? 'none'
  return <div className="flex min-w-0 flex-wrap items-center gap-1">
    <span className={`tp-tone-tag tone-${tones[status]}`}>{labels[status]}</span>
    {item.uiCoverage?.links.map(link => <span key={link.linkId} className="min-w-0 break-all">
      <Link to={`/ui-cases/${link.uiCaseId}`} onClick={event => event.stopPropagation()}>{link.uiCaseName}</Link>
      {link.uiCaseInvalidated && '（已失效）'}
      {detail && <span> · {labels[link.coverage]} {link.limitations}</span>}
    </span>)}
  </div>
}

export function FunctionUiCoverage({ item, projectId }: { item: FunctionCaseLibraryItem; projectId: string }) {
  const [open, setOpen] = useState(false)
  const client = useQueryClient()
  const bind = useMutation({
    mutationFn: ({ id, coverage, limitations }: { id: string; coverage: 'full' | 'partial'; limitations: string }) =>
      api.addUiCaseFunctionLink(id, { functionCaseId: item.caseId!, coverage, limitations }),
    onSuccess: () => { setOpen(false); void refreshCoverage(client) },
    onError: error => message.error(getErrorMessage(error)),
  })
  return <section className="mb-4 flex flex-wrap items-center gap-3">
    <strong>UI 自动化覆盖</strong>
    <CoverageLinks item={item} detail />
    <ProjectActionButton action="write" disabled={!item.caseId || Boolean(item.invalidatedAt)} onClick={() => setOpen(true)}>绑定已有 UI 用例</ProjectActionButton>
    {open && <CaseReferencePicker projectId={projectId} excluded={item.uiCoverage?.links.map(link => link.uiCaseId) ?? []}
      pending={bind.isPending} target="ui" onClose={() => setOpen(false)} onConfirm={([id], coverage, limitations) => bind.mutate({ id, coverage, limitations })} />}
  </section>
}
