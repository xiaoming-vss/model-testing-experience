import { useLayoutEffect, useState, useSyncExternalStore } from 'react'
import { useIsFetching, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { api } from '@/services/api'
import type { PerfSuite, PerfSuiteCase } from '../types'
import { updatePerfCaseInYaml, type PerfCaseFormValues } from '../utils/perfCaseForm'
import {
  confirmPerfCaseBaseline, getPerfCaseBaselineRefresh, getPerfCaseWrite, getPerfDraftSession, subscribeToPerfDraftSession,
  type PerfCaseBaseline, type PerfCaseDraft, type PerfCaseWrite,
} from '../utils/perfDraftStore'
import { readPerfCaseBaseline, rebasePerfCaseDraft } from '../utils/rebasePerfCaseDraft'

type Editor = {
  suiteId: string
  caseId: string
  session: ReturnType<typeof getPerfDraftSession>
  baseline: PerfCaseBaseline
  yaml: string
  form: PerfCaseFormValues | null
  refreshRevision?: number
  draftConflict: boolean
}

function hydrateEditor(suiteId: string, serverCase: PerfSuiteCase, session: Editor['session'], refreshRevision?: number): Editor {
  const baseline = readPerfCaseBaseline(serverCase)
  const oldDraft = session.get(serverCase.caseId)
  const rebased = oldDraft && rebasePerfCaseDraft(oldDraft, baseline)
  if (rebased) session.set(serverCase.caseId, rebased)
  const draft = rebased ?? oldDraft
  return {
    suiteId, caseId: serverCase.caseId, session, refreshRevision,
    baseline: draft?.baseline ?? baseline,
    yaml: draft?.yaml ?? baseline.yaml,
    form: draft?.form ?? baseline.form,
    draftConflict: Boolean(oldDraft && !rebased),
  }
}

function newestCase(client: QueryClient, suiteId: string, incoming: PerfSuiteCase) {
  const cached = client.getQueryData<PerfSuite>(['perfSuite', suiteId])?.cases.find(item => item.caseId === incoming.caseId)
  return cached && cached.version >= incoming.version ? cached : incoming
}

export function usePerfCaseEditorState(suiteId: string, activeCase: PerfSuiteCase | undefined, canWrite: boolean) {
  const client = useQueryClient()
  const session = useSyncExternalStore(subscribeToPerfDraftSession, getPerfDraftSession)
  const caseId = activeCase?.caseId ?? ''
  const revision = useSyncExternalStore(subscribeToPerfDraftSession, () => getPerfCaseBaselineRefresh(caseId))
  const suiteFetching = useIsFetching({ queryKey: ['perfSuite', suiteId], exact: true })
  const [editor, setEditor] = useState<Editor | null>(null)
  const current = editor?.session === session && editor.suiteId === suiteId && editor.caseId === caseId ? editor : null
  const refresh = useQuery({
    queryKey: ['perfCaseWriteBaseline', suiteId, caseId, revision],
    enabled: Boolean(caseId && revision && canWrite),
    retry: false,
    staleTime: Infinity,
    queryFn: async ({ signal }) => {
      const suite = await api.getPerfSuite(suiteId, { cache: 'no-store', signal })
      const item = suite.cases.find(row => row.caseId === caseId)
      if (!item) throw new Error('测试集中已无此用例')
      return item
    },
  })

  useLayoutEffect(() => {
    if (session !== getPerfDraftSession()) return
    if (!activeCase) {
      if (editor) setEditor(null)
      return
    }
    if (revision && refresh.data && revision === getPerfCaseBaselineRefresh(caseId)) {
      const key = ['perfSuite', suiteId]
      // 先让普通列表请求合入成员变动，再将重读结果合入当前用例。
      if (suiteFetching || client.isFetching({ queryKey: key, exact: true })) return
      if (current?.refreshRevision === revision) {
        // 等刷新后的表单提交到当前编辑器，再开放写入。
        confirmPerfCaseBaseline(caseId, revision)
        return
      }
      const baseline = newestCase(client, suiteId, refresh.data)
      client.setQueryData<PerfSuite>(key, suite => suite && {
        ...suite,
        cases: suite.cases.map(item => item.caseId === caseId ? baseline : item),
      })
      setEditor(hydrateEditor(suiteId, baseline, session, revision))
    } else if (!current) {
      setEditor(hydrateEditor(suiteId, newestCase(client, suiteId, activeCase), session))
    }
  }, [activeCase, caseId, client, current, editor, refresh.data, revision, session, suiteFetching, suiteId])

  function applyForm(form: PerfCaseFormValues) {
    if (!current || !activeCase || session !== getPerfDraftSession()) return
    const server = newestCase(client, suiteId, activeCase)
    const changed: PerfCaseDraft = { form, yaml: updatePerfCaseInYaml(current.yaml, form), baseline: current.baseline }
    const rebased = current.draftConflict ? rebasePerfCaseDraft(changed, readPerfCaseBaseline(server)) : changed
    const draft = rebased ?? changed
    if (rebased && !getPerfCaseWrite(caseId) && draft.yaml === server.yaml && draft.form.name === server.name) session.delete(caseId)
    else session.set(caseId, draft)
    setEditor({ ...current, ...draft, draftConflict: !rebased })
  }

  function resetCase() {
    if (!current || session !== getPerfDraftSession()) return
    session.delete(caseId)
    setEditor(null)
  }

  function acknowledgeWrite(submitted: Editor, submittedDraft: PerfCaseDraft | undefined, saved: PerfCaseBaseline, submittedName: string, type: PerfCaseWrite['type']) {
    const draft = session.get(submitted.caseId)
    const keepDraft = draft && (draft !== submittedDraft || (type !== 'save' && draft.form.name !== saved.name))
    const afterSubmit = keepDraft && {
      ...draft,
      baseline: draft.baseline === submitted.baseline
        ? { name: submittedName, yaml: submitted.yaml, form: submitted.form }
        : draft.baseline,
    }
    const rebased = afterSubmit && rebasePerfCaseDraft(afterSubmit, saved)
    if (afterSubmit) session.set(submitted.caseId, rebased || afterSubmit)
    else session.delete(submitted.caseId)

    setEditor(latest => {
      if (!latest || latest.session !== session || latest.caseId !== submitted.caseId || latest.suiteId !== submitted.suiteId) return latest
      if (afterSubmit && latest.form === draft?.form && latest.yaml === draft.yaml) {
        return { ...latest, ...(rebased || afterSubmit), draftConflict: !rebased }
      }
      if (latest !== submitted && latest.form !== latest.baseline.form) return latest
      const form = type === 'save' || latest !== submitted ? saved.form : submitted.form
      return { ...latest, baseline: saved, form, yaml: saved.yaml, draftConflict: false }
    })
  }

  const dirty = Boolean(current?.form && activeCase && (
    current.draftConflict || current.yaml !== activeCase.yaml || current.form.name !== activeCase.name
  ))
  return { current, acknowledgeWrite, session, applyForm, resetCase, dirty, baselineBlocked: Boolean(revision), baselineRefresh: refresh }
}
