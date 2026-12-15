import { dataToYaml, readPerfCaseForm, stepToYaml, updatePerfCaseInYaml } from './perfCaseForm'
import type { PerfCaseBaseline, PerfCaseDraft } from './perfDraftStore'
import type { PerfLoadFormValues } from './perfLoadModel'

export function readPerfCaseBaseline({ name, yaml }: Pick<PerfCaseBaseline, 'name' | 'yaml'>): PerfCaseBaseline {
  return { name, yaml, form: readPerfCaseForm(yaml, { name }) }
}

function equal(left: unknown, right: unknown) {
  return JSON.stringify(left) === JSON.stringify(right)
}

function mergeValue<T>(base: T, draft: T, server: T, serialize: (value: T) => unknown = value => value): T | undefined {
  if (equal(base, draft)) return server
  if (equal(serialize(base), serialize(server)) || equal(serialize(draft), serialize(server))) return draft
}

function mergeLoad(base: PerfLoadFormValues, draft: PerfLoadFormValues, server: PerfLoadFormValues) {
  if (base.model !== draft.model || base.model !== server.model) return mergeValue(base, draft, server)

  const merged = { ...server }
  for (const key of Object.keys(base) as Array<keyof PerfLoadFormValues>) {
    const value = mergeValue(base[key], draft[key], server[key])
    if (value === undefined) return undefined
    Object.assign(merged, { [key]: value })
  }
  return merged
}

export function rebasePerfCaseDraft(draft: PerfCaseDraft, server: PerfCaseBaseline): PerfCaseDraft | undefined {
  if (draft.baseline.name === server.name && draft.baseline.yaml === server.yaml) return draft
  const base = draft.baseline.form
  if (!base || !server.form) return undefined

  const name = mergeValue(base.name, draft.form.name, server.form.name)
  const load = mergeLoad(base.load, draft.form.load, server.form.load)
  const steps = mergeValue(base.steps, draft.form.steps, server.form.steps, items => items.map(step => ({...stepToYaml(step), chainId:step.chainId})))
  const data = mergeValue(base.data, draft.form.data, server.form.data, items => items.map(dataToYaml))
  if (name === undefined || !load || !steps || !data) return undefined

  const form = { name, load, steps, data }
  return { form, yaml: updatePerfCaseInYaml(server.yaml, form), baseline: server }
}
