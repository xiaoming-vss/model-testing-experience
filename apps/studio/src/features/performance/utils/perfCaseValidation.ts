import type { PerfCaseFormValues } from './perfCaseForm'
import { perfLoadFormError } from './perfLoadModel'

export function perfCaseFormErrors(form: PerfCaseFormValues): string[] {
  const errors: string[] = []
  if (!form.name.trim()) errors.push('用例名称不能为空')
  const loadError = perfLoadFormError(form.load, form.steps.length)
  if (loadError) errors.push(loadError)
  if (form.steps.length === 0) errors.push('至少需要一个 API 步骤')

  if (form.load.chains) {
    const bound = form.load.chains.flatMap(c => c.dataNames).sort()
    if (JSON.stringify(bound) !== JSON.stringify(form.data.map(d => d.name).sort())) errors.push('每项数据引用须分配给一条业务链')
    for (const c of form.load.chains) if (!form.steps.some(s => s.chainId === c.scenarioId)) errors.push(c.scenarioId+' 至少需要一个步骤')
  }
  const stepNames = new Set<string>()
  form.steps.forEach((step, index) => {
    const label = `步骤 ${index + 1}`
    if (!step.name.trim()) errors.push(`${label}：步骤名称不能为空`)
    if (stepNames.has(JSON.stringify([step.chainId,step.name.trim()]))) errors.push(`${label}：步骤名称重复`)
    stepNames.add(JSON.stringify([step.chainId,step.name.trim()]))
    if (!step.path.trim()) errors.push(`${label}：请求路径不能为空`)
    if (step.expectedStatuses.some((status) => !Number.isInteger(status) || status < 100 || status > 599)
      || new Set(step.expectedStatuses).size !== step.expectedStatuses.length) {
      errors.push(`${label}：预期状态码须为不重复的 100 至 599 整数`)
    }
    if (step.bodyMode === 'json' && step.bodyText.trim()) {
      try {
        JSON.parse(step.bodyText)
      } catch {
        errors.push(`${label}：请求体不是合法 JSON`)
      }
    }
    const headerNames = new Set<string>()
    step.headers.forEach(header => {
      const name = header.name.trim()
      if (!name) return
      if (headerNames.has(name)) errors.push(`${label}：请求头 ${name} 重复`)
      headerNames.add(name)
    })
    step.extract.forEach(item => {
      if (!item.name.trim()) errors.push(`${label}：提取变量名不能为空`)
      if (item.source !== 'regex' && !item.path.trim()) errors.push(`${label}：提取变量 ${item.name || '未命名'} 缺少路径`)
      if (item.source === 'regex' && !item.pattern.trim()) errors.push(`${label}：提取变量 ${item.name || '未命名'} 缺少正则`)
    })
    step.checks.forEach((check, checkIndex) => {
      const checkLabel = `${label} 校验 ${checkIndex + 1}`
      if (check.type === 'json' && !check.path.trim()) errors.push(`${checkLabel}：JSON 路径不能为空`)
      if (check.type === 'header' && !check.name.trim()) errors.push(`${checkLabel}：响应头名称不能为空`)
      if ((check.op === 'regex' || check.op === 'contains') && !check.pattern.trim()) errors.push(`${checkLabel}：匹配内容不能为空`)
      if ((check.type === 'status' || check.op === 'gte' || check.op === 'lte') && !Number.isFinite(Number(check.value))) {
        errors.push(`${checkLabel}：校验值必须是数字`)
      }
    })
  })

  const dataNames = new Set<string>()
  form.data.forEach((entry, index) => {
    const label = `数据 ${index + 1}`
    if (!entry.name.trim()) errors.push(`${label}：数据名不能为空`)
    if (dataNames.has(entry.name.trim())) errors.push(`${label}：数据名重复`)
    dataNames.add(entry.name.trim())
    if (!entry.source.trim() && (!entry.rows || entry.rows.length === 0)) errors.push(`${label}：需要选择数据文件或提供内嵌数据`)
  })

  return errors
}
