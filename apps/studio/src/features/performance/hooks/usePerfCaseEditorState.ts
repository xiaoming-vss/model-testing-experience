import { useLayoutEffect, useState, useSyncExternalStore } from 'react'
import { useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { api } from '@/services/api'
import type { PerfSuite, PerfSuiteCase } from '../types'
import { updatePerfCaseInYaml, type PerfCaseFormValues } from '../utils/perfCaseForm'
import {
  confirmPerfCaseBaseline, getPerfCaseBaselineRefresh, getPerfDraftSession, subscribeToPerfDraftSession,
  type PerfCaseBaseline, type PerfCaseDraft,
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
      if (current?.refreshRevision === revision) {
        // 等刷新后的表单提交到当前编辑器，再开放写入。
        confirmPerfCaseBaseline(caseId, revision)
        return
      }
      const key = ['perfSuite', suiteId]
      void client.cancelQueries({ queryKey: key, exact: true })
      const baseline = newestCase(client, suiteId, refresh.data)
      client.setQueryData<PerfSuite>(key, suite => suite && {
        ...suite,
        cases: suite.cases.map(item => item.caseId === caseId ? baseline : item),
      })
      setEditor(hydrateEditor(suiteId, baseline, session, revision))
    } else if (!current) {
      setEditor(hydrateEditor(suiteId, newestCase(client, suiteId, activeCase), session))
    }
  }, [activeCase, caseId, client, current, editor, refresh.data, revision, session, suiteId])

  function applyForm(form: PerfCaseFormValues) {
    if (!current || !activeCase || session !== getPerfDraftSession()) return
    const server = newestCase(client, suiteId, activeCase)
    const changed: PerfCaseDraft = { form, yaml: updatePerfCaseInYaml(current.yaml, form), baseline: current.baseline }
    const rebased = current.draftConflict ? rebasePerfCaseDraft(changed, readPerfCaseBaseline(server)) : changed
    const draft = rebased ?? changed
    if (rebased && draft.yaml === server.yaml && draft.form.name === server.name) session.delete(caseId)
    else session.set(caseId, draft)
    setEditor({ ...current, ...draft, draftConflict: !rebased })
  }

  function resetCase() {
    if (!current || session !== getPerfDraftSession()) return
    session.delete(caseId)
    setEditor(null)
  }

  const dirty = Boolean(current?.form && activeCase && (
    current.draftConflict || current.yaml !== activeCase.yaml || current.form.name !== activeCase.name
  ))
  return { current, setEditor, session, applyForm, resetCase, dirty, baselineBlocked: Boolean(revision), baselineRefresh: refresh }
}
