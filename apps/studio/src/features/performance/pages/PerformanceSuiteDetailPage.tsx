import { downloadFile } from '../utils/downloadPerfFile'
import { useEffect, useMemo, useState } from 'react'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import '@/shared/styles/surface-tokens.css'
import {
  AppstoreOutlined,
  ArrowLeftOutlined,
  DownOutlined,
  HistoryOutlined,
  PlusOutlined,
  SaveOutlined,
  SlidersOutlined,
} from '@ant-design/icons'
import {
  Alert,
  Button,
  Card,
  Empty,
  Form,
  Input,
  Popconfirm,
  Select,
  Space,
  Tag,
  Tooltip,
  Typography,
} from 'antd'
import { CaseInvalidatedTag } from '@/shared/components/CaseInvalidatedTag'
import { CaseInvalidationModal } from '@/shared/components/CaseInvalidationModal'
import { TextCodeEditor } from '@/shared/components/TextCodeEditor/TextCodeEditor'
import {
  isCaseInvalidated,
  type CaseInvalidationFilter,
} from '@/shared/utils/caseInvalidation'
import { ProjectAccessScope } from '@/domain/projects/components/ProjectAccessScope'
import { ProjectActionButton } from '@/domain/projects/components/ProjectActionButton'
import { useProjectAccess } from '@/domain/projects/hooks/useProjectAccess'
import { EnvironmentDrawer } from '@/domain/projects/components/EnvironmentDrawer'
import { api, listItems } from '@/services/api'
import { MethodBadge } from '@/shared/components/MethodBadge'
import { message } from '@/shared/utils/feedback'
import { formatTime, getErrorMessage, normalizeEnvironmentId } from '@/utils/format'
import type { PerfSuite, PerfSuiteCase } from '../types'
import { buildDefaultPerfYaml } from '../utils/perf'
import { formatPerfLoadSummary } from '../utils/perfLoadModel'
import {
  createPerfStep,
  perfCaseFormErrors,
  readPerfCaseForm,
  variablesBeforeStep,
  type PerfCaseFormValues,
  type PerfStepFormValues,
} from '../utils/perfCaseForm'
import { PerfCaseConsoleDock } from '../components/PerfCaseConsoleDock'
import { PerfCaseDataSection } from '../components/PerfCaseWorkbench'
import { PerfContractToggle, type PerfContractView } from '../components/PerfContractToggle'
import { PerfMixedEditor } from '../components/PerfMixedEditor'
import { PerfLoadModelForm } from '../components/PerfLoadModelForm'
import { PerfStepEditor } from '../components/PerfStepsEditor'
import { PerfSuiteRunOverlays } from '../components/PerfSuiteRunOverlays'
import { usePerfCaseEditor } from '../hooks/usePerfCaseEditor'
import { usePerfCaseRuns } from '../hooks/usePerfCaseRuns'
import { usePerfSuiteRunModals } from '../hooks/usePerfSuiteRunModals'
import { PerfCaseEditorAlerts } from '../components/PerfCaseEditorAlerts'
import editorTitleStyles from '@/shared/styles/editor-title-input.module.css'
import workbenchStyles from '../styles/perf-workbench.module.css'

const { Text } = Typography

export function PerformanceSuiteDetailPage() {
  const { suiteId = '' } = useParams()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const [searchParams, setSearchParams] = useSearchParams()
  const suiteQuery = useQuery({
    queryKey: ['perfSuite', suiteId],
    queryFn: () => api.getPerfSuite(suiteId),
    enabled: Boolean(suiteId),
  })
  const suite = suiteQuery.data
  const projectId = suite?.projectId
  const { can } = useProjectAccess(projectId ?? '')
  const canWrite = can('write')
  const canExecute = can('execute')
  const [invalidatedFilter, setInvalidatedFilter] = useState<CaseInvalidationFilter>('all')
  const [caseStatusOpen, setCaseStatusOpen] = useState(false)
  const requestedCaseId = searchParams.get('case') ?? ''
  const requestedSuiteRunId = searchParams.get('suiteRunId') ?? ''
  const visibleCases = useMemo(
    () =>
      (suite?.cases ?? []).filter((item) => {
        if (invalidatedFilter === 'valid') return !isCaseInvalidated(item)
        if (invalidatedFilter === 'invalid') return isCaseInvalidated(item)
        return true
      }),
    [invalidatedFilter, suite?.cases],
  )
  const invalidatedCount = useMemo(
    () => (suite?.cases ?? []).filter((item) => isCaseInvalidated(item)).length,
    [suite?.cases],
  )
  const activeCase = visibleCases.find((item) => item.caseId === requestedCaseId) ?? visibleCases[0]
  const activeCaseId = activeCase?.caseId ?? ''
  const requestedStepParam = searchParams.get('step')
  const requestedStepIndex = requestedStepParam !== null && /^\d+$/.test(requestedStepParam)
    ? Number(requestedStepParam)
    : null

  const { current, dirty, applyForm, resetCase, saveCase, removeFile, attach, uploadProps, write, writeBlocked, session, baselineRefresh } =
    usePerfCaseEditor(suiteId, activeCase, canWrite)
  const activeForm = current?.form ?? null
  const uploading = write?.type === 'attach'
  const saving = write?.type === 'save'
  const [collapsedCaseIds, setCollapsedCaseIds] = useState<Set<string>>(() => new Set())
  const [contractView, setContractView] = useState<PerfContractView>('visual')
  const [runOpen, setRunOpen] = useState(false)
  const [caseRunOpen, setCaseRunOpen] = useState(false)
  const [environmentDrawerOpen, setEnvironmentDrawerOpen] = useState(false)
  const [selectedEnvironmentId, setSelectedEnvironmentId] = useState<string | undefined>(undefined)
  const [createCaseOpen, setCreateCaseOpen] = useState(false)
  const [createCaseForm] = Form.useForm<{ name: string }>()
  const suiteRuns = usePerfSuiteRunModals({
    projectId,
    suiteId,
    initialSuiteRunId: requestedSuiteRunId,
    onClearInitialSuiteRunId: () => {
      const next = new URLSearchParams(searchParams)
      next.delete('suiteRunId')
      setSearchParams(next, { replace: true })
    },
  })
  const caseRuns = usePerfCaseRuns({
    projectId,
    activeCaseId,
    onSelectCase: selectCase,
  })

  const batchInvalidateCasesMutation = useMutation({
    mutationFn: ({ caseIds, invalidated }: { caseIds: string[]; invalidated: boolean }) =>
      api.batchInvalidatePerfCases(projectId!, caseIds, invalidated),
    onSuccess: (result, { invalidated }) => {
      message.success(
        invalidated
          ? `已标记失效 ${result?.updatedCount ?? 0} 条用例`
          : `已恢复有效 ${result?.updatedCount ?? 0} 条用例`,
      )
      queryClient.invalidateQueries({ queryKey: ['perfSuite', suiteId] })
      setCaseStatusOpen(false)
    },
    onError: (error) => message.error(getErrorMessage(error)),
  })

  const environmentsQuery = useQuery({
    queryKey: ['testEnvironments', projectId, 'perf'],
    queryFn: () => api.getApiEnvironments(projectId!, 'perf'),
    enabled: Boolean(projectId),
  })
  const environments = listItems(environmentsQuery.data)
  const selectedEnvironment = environments.find((environment) => normalizeEnvironmentId(environment) === selectedEnvironmentId)
    ?? environments.find((environment) => environment.isDefault)
    ?? environments[0]
  const resolvedEnvironmentId = selectedEnvironment ? normalizeEnvironmentId(selectedEnvironment) : undefined
  const environmentOptions = environments.map((environment) => ({
    label: `${environment.name}${environment.isDefault ? '（默认）' : ''}`,
    value: normalizeEnvironmentId(environment),
  }))

  useEffect(() => {
    if (!activeForm || requestedStepIndex === null) return
    if (requestedStepIndex >= 0 && requestedStepIndex < activeForm.steps.length) return
    const next = new URLSearchParams(searchParams)
    next.delete('step')
    setSearchParams(next, { replace: true })
  }, [activeForm, requestedStepIndex, searchParams, setSearchParams])

  const parsedCaseForms = useMemo(() => {
    const forms = new Map<string, PerfCaseFormValues | null>()
    for (const item of suite?.cases ?? []) {
      forms.set(item.caseId, readPerfCaseForm(item.yaml, {
        name: item.name,
      }))
    }
    return forms
  }, [suite])
  const formForCase = (item: PerfSuiteCase) => item.caseId === activeCaseId && activeForm
    ? activeForm
    : parsedCaseForms.get(item.caseId) ?? null
  const selectedStepIndex = activeForm && requestedStepIndex !== null
    && requestedStepIndex >= 0 && requestedStepIndex < activeForm.steps.length
      ? requestedStepIndex
      : null
  const selectedStep = selectedStepIndex !== null && activeForm
    ? activeForm.steps[selectedStepIndex]
    : null
  const errors = useMemo(() => activeForm ? perfCaseFormErrors(activeForm) : [], [activeForm])
  function toggleCase(caseId: string) {
    setCollapsedCaseIds(current => {
      const next = new Set(current)
      if (next.has(caseId)) next.delete(caseId)
      else next.add(caseId)
      return next
    })
  }

  function selectCase(caseId: string) {
    if (caseId === activeCaseId) {
      if (searchParams.has('step')) {
        const next = new URLSearchParams(searchParams)
        next.delete('step')
        setSearchParams(next, { replace: true })
      }
      return
    }
    const next = new URLSearchParams(searchParams)
    next.set('case', caseId)
    next.delete('step')
    setSearchParams(next, { replace: true })
  }

  function selectStep(caseId: string, stepIndex: number) {
    const next = new URLSearchParams(searchParams)
    next.set('case', caseId)
    next.set('step', String(stepIndex))
    setSearchParams(next, { replace: true })
  }

  function backToCase() {
    if (!searchParams.has('step')) return
    const next = new URLSearchParams(searchParams)
    next.delete('step')
    setSearchParams(next, { replace: true })
  }

  function addStep() {
    if (!activeForm || !activeCase) return
    const step = createPerfStep({ name: `step-${activeForm.steps.length + 1}` })
    const steps = [...activeForm.steps, step]
    applyForm({ ...activeForm, steps })
    const next = new URLSearchParams(searchParams)
    next.set('case', activeCase.caseId)
    next.set('step', String(steps.length - 1))
    setSearchParams(next, { replace: true })
  }

  function updateSelectedStep(patch: Partial<PerfStepFormValues>) {
    if (!activeForm || selectedStepIndex === null) return
    applyForm({
      ...activeForm,
      steps: activeForm.steps.map((step, index) => index === selectedStepIndex ? { ...step, ...patch } : step),
    })
  }

  function moveSelectedStep(offset: -1 | 1) {
    if (!activeForm || selectedStepIndex === null) return
    const target = selectedStepIndex + offset
    if (target < 0 || target >= activeForm.steps.length || activeForm.steps[target].chainId !== activeForm.steps[selectedStepIndex].chainId) return
    const steps = [...activeForm.steps]
    const [step] = steps.splice(selectedStepIndex, 1)
    steps.splice(target, 0, step)
    applyForm({ ...activeForm, steps })
    const next = new URLSearchParams(searchParams)
    next.set('step', String(target))
    setSearchParams(next, { replace: true })
  }

  function removeSelectedStep() {
    if (!activeForm || selectedStepIndex === null) return
    const steps = activeForm.steps.filter((_, index) => index !== selectedStepIndex)
    applyForm({ ...activeForm, steps })
    const next = new URLSearchParams(searchParams)
    if (steps.length === 0) next.delete('step')
    else next.set('step', String(Math.min(selectedStepIndex, steps.length - 1)))
    setSearchParams(next, { replace: true })
  }

  const createCaseMutation = useMutation({
    mutationFn: (values: { name: string }) => {
      if (!projectId) throw new Error('项目尚未就绪')
      const name = values.name.trim()
      return api.createPerfCase(projectId, {
        name,
        yaml: buildDefaultPerfYaml(name),
        suiteId,
      })
    },
    onSuccess: async (created) => {
      setCreateCaseOpen(false)
      createCaseForm.resetFields()
      await queryClient.invalidateQueries({ queryKey: ['perfSuite', suiteId] })
      queryClient.invalidateQueries({ queryKey: ['perfSuites', projectId] })
      const next = new URLSearchParams(searchParams)
      next.set('case', created.caseId)
      next.delete('step')
      setSearchParams(next, { replace: true })
      message.success('性能用例已创建')
    },
    onError: (error) => message.error(getErrorMessage(error)),
  })

  const deleteCaseMutation = useMutation({
    mutationFn: (caseId: string) => api.deletePerfCase(caseId),
    onSuccess: async (_result, caseId) => {
      session.delete(caseId)
      setCollapsedCaseIds(current => {
        const next = new Set(current)
        next.delete(caseId)
        return next
      })
      queryClient.setQueryData<PerfSuite>(['perfSuite', suiteId], current => current ? {
        ...current,
        cases: current.cases.filter(item => item.caseId !== caseId),
      } : current)
      if (caseId === activeCaseId) {
        const next = new URLSearchParams(searchParams)
        next.delete('case')
        next.delete('step')
        setSearchParams(next, { replace: true })
      }
      await queryClient.invalidateQueries({ queryKey: ['perfSuite', suiteId] })
      queryClient.invalidateQueries({ queryKey: ['perfSuites', projectId] })
      queryClient.invalidateQueries({ queryKey: ['perfSuiteRuns'] })
      queryClient.invalidateQueries({ queryKey: ['perfSuiteRun'] })
      message.success('性能用例已删除')
    },
    onError: (error) => message.error(getErrorMessage(error)),
  })

  const runBlockedReason = !suite
    ? '测试集加载中'
    : suite.cases.length === 0
      ? '测试集没有用例'
      : !suite.cases.some((item) => !isCaseInvalidated(item))
        ? '测试集没有有效用例'
        : !resolvedEnvironmentId
          ? '请先选择性能环境'
          : ''
  const formErrorsAlert = errors.length || baselineRefresh.isError || current?.draftConflict
    ? <PerfCaseEditorAlerts errors={errors} refreshError={baselineRefresh.error} refreshing={baselineRefresh.isFetching}
      onRetry={() => void baselineRefresh.refetch()} draftConflict={Boolean(current?.draftConflict)} />
    : null

  return <ProjectAccessScope projectId={projectId ?? ''}>
    {suiteQuery.isError ? <Alert showIcon type="error" title={getErrorMessage(suiteQuery.error)} /> : null}
    <div className="workbench-page api-automation-page functional-test-page tp-list-surface api-test-page tp-surface">
      <div className="api-automation-content">
        <section className="tp-board flex min-h-0 flex-1 flex-col">
          <div className="tp-list-toolbar lg:flex-nowrap">
            <div className="flex min-w-0 flex-1 items-center gap-2.5">
              <Button type="text" icon={<ArrowLeftOutlined />} aria-label="返回性能测试" className="shrink-0" onClick={() => navigate('/testing?tab=perf')} />
              <div className="flex min-w-0 flex-1 items-center gap-2.5">
                <h1 className="tp-list-title max-w-[280px] shrink-0 truncate" title={suite?.name ?? '性能测试集'}>
                  {suite?.name ?? '性能测试集'}
                </h1>
                {suite ? <Tag color="blue" className="m-0 shrink-0 rounded-full px-2 text-[11px]">{suite.cases.length} 个用例{invalidatedCount > 0 ? ` · ${invalidatedCount} 已失效` : ''}</Tag> : null}
                <span className="hidden h-4 w-px shrink-0 bg-app-surface-border sm:inline-block" aria-hidden="true" />
                <span
                  className="min-w-0 truncate text-xs text-app-surface-text-muted"
                  title={suite ? `${suite.description || '暂无测试集描述'} · 最近更新 ${formatTime(suite.updatedAt)}` : undefined}
                >
                  {suite?.description || '暂无测试集描述'} · 最近更新 {formatTime(suite?.updatedAt)}
                </span>
              </div>
            </div>
            <div className="flex shrink-0 flex-nowrap items-center gap-2">
              <Select
                className="min-w-[140px] max-w-[200px]"
                size="small"
                value={resolvedEnvironmentId}
                options={environmentOptions}
                loading={environmentsQuery.isLoading}
                placeholder="选择性能环境"
                popupMatchSelectWidth={false}
                disabled={!projectId || environments.length === 0}
                onChange={setSelectedEnvironmentId}
              />
              <Button
                size="small"
                icon={<SlidersOutlined />}
                title="环境"
                aria-label="环境"
                onClick={() => setEnvironmentDrawerOpen(true)}
              >
                环境
              </Button>
              <Space size={8} className="shrink-0">
                <Button icon={<HistoryOutlined />} onClick={() => suiteRuns.setHistoryOpen(true)}>
                  运行记录{suiteRuns.runCount > 0 ? ` (${suiteRuns.runCount})` : ''}
                </Button>
                <Tooltip title={runBlockedReason}>
                  <ProjectActionButton
                    action="execute"
                    projectId={projectId}
                    type="primary"
                    operation="run"
                    disabled={Boolean(runBlockedReason)}
                    onClick={() => setRunOpen(true)}
                  >
                    运行测试集
                  </ProjectActionButton>
                </Tooltip>
              </Space>
            </div>
          </div>

          {suiteQuery.isPending ? <div className="grid min-h-[220px] flex-1 place-items-center"><Empty description="性能测试集加载中..." /></div> : suite ? <>
            <div className="grid min-h-0 flex-1 grid-cols-1 items-stretch gap-3 xl:grid-cols-[300px_minmax(0,1fr)]">
              <aside className={`${workbenchStyles.workbenchPanel} flex h-full min-h-0 flex-col overflow-hidden`}>
                <div className="flex flex-none items-center justify-between border-b border-[var(--srf-divider)] px-3.5 py-2.5">
                  <span className="inline-flex items-center gap-2 text-[13px] font-semibold text-app-surface-text">
                    <AppstoreOutlined className="text-app-surface-text-muted" />
                    用例与接口
                  </span>
                  <Space size={4}>
                    <Tooltip title="管理用例状态"><Button type="text" size="small" disabled={!canWrite || !projectId} onClick={() => setCaseStatusOpen(true)}>用例状态</Button></Tooltip>
                    <Tooltip title="新增用例"><Button type="text" size="small" icon={<PlusOutlined />} aria-label="新增用例" disabled={!canWrite} onClick={() => setCreateCaseOpen(true)} /></Tooltip>
                  </Space>
                </div>

                <div className={`${workbenchStyles.filterStrip} flex flex-none flex-wrap items-center gap-1.5 px-3 py-2 text-xs text-app-surface-text-muted`}>
                  <span className="mr-1 text-[11px]">状态</span>
                  {([
                    ['all', '全部'],
                    ['valid', '有效'],
                    ['invalid', '已失效'],
                  ] as const).map(([value, label]) => (
                    <button
                      key={value}
                      type="button"
                      className={`tp-chip${invalidatedFilter === value ? ' active' : ''}`}
                      aria-pressed={invalidatedFilter === value}
                      onClick={() => setInvalidatedFilter(value)}
                    >
                      {label}
                    </button>
                  ))}
                </div>

                <div className="min-h-0 flex-1 overflow-auto p-2">
                <div className="grid gap-2">
                  {visibleCases.map((item) => {
                    const index = suite.cases.findIndex((entry) => entry.caseId === item.caseId)
                    const form = formForCase(item)
                    const steps = form?.steps ?? []
                    const collapsed = collapsedCaseIds.has(item.caseId)
                    const selected = item.caseId === activeCaseId
                    const context = selected && selectedStepIndex !== null
                    return <div key={item.caseId} className="min-w-0">
                      <div className={`${workbenchStyles.caseRow} ${selected && !context ? workbenchStyles.caseRowSelected : ''} flex min-w-0 items-start gap-1.5 px-1.5 py-2`}>
                        <button
                          type="button"
                          className="mt-0.5 grid h-5 w-4 shrink-0 place-items-center rounded border-0 bg-transparent p-0 text-app-surface-text-muted hover:bg-app-surface-hover"
                          aria-label={`${collapsed ? '展开' : '收起'} ${item.name}`}
                          onClick={() => toggleCase(item.caseId)}
                        >
                          <DownOutlined className={`text-[10px] transition-transform ${collapsed ? '-rotate-90' : ''}`} />
                        </button>
                        <button
                          type="button"
                          className="flex min-w-0 flex-1 flex-col border-0 bg-transparent p-0 text-left"
                          onClick={() => selectCase(item.caseId)}
                        >
                          <span className={`flex w-full min-w-0 items-center gap-2 ${selected ? 'pr-[76px]' : 'pr-6'}`}>
                            <span className={workbenchStyles.caseIndex}>{index + 1}</span>
                            <span className={`min-w-0 flex-1 truncate text-[13px] font-semibold ${selected ? 'text-app-accent' : 'text-app-surface-text'}`}>{item.name}</span>
                            <CaseInvalidatedTag invalidatedAt={item.invalidatedAt} className="flex-none" />
                          </span>
                          <span className="mt-1 block w-full truncate pl-7 text-[11px] text-app-surface-text-muted">
                            {form ? formatPerfLoadSummary(form.load) : '未配置负载'} · {steps.length} 个接口
                          </span>
                        </button>
                        {selected ? <div className="absolute right-1.5 top-1.5 flex shrink-0 items-center gap-0.5">
                          <Tooltip title={isCaseInvalidated(item) ? '失效用例不能运行' : '运行用例'}>
                            <ProjectActionButton
                              action="execute"
                              projectId={projectId}
                              title="运行用例"
                              type="text"
                              shape="circle"
                              size="small"
                              operation="run"
                              iconOnly
                              aria-label={`运行用例 ${item.name}`}
                              disabled={isCaseInvalidated(item)}
                              onClick={() => {
                                if (dirty) {
                                  message.warning('当前用例有未保存修改，请先保存后再运行')
                                  return
                                }
                                setCaseRunOpen(true)
                              }}
                            />
                          </Tooltip>
                          <Tooltip title="查看运行记录">
                            <Button
                              type="text"
                              shape="circle"
                              size="small"
                              icon={<HistoryOutlined />}
                              aria-label={`查看用例 ${item.name} 的运行记录`}
                              onClick={() => caseRuns.openHistory(item.caseId)}
                            />
                          </Tooltip>
                          <Popconfirm
                            title="确认删除该用例？"
                            description="用例及其性能运行记录会一并删除，且无法恢复。"
                            okText="删除"
                            cancelText="取消"
                            okButtonProps={{ danger: true }}
                            disabled={!canWrite}
                            onConfirm={() => deleteCaseMutation.mutate(item.caseId)}
                          >
                            <Tooltip title="删除用例">
                              <ProjectActionButton
                                action="write"
                                projectId={projectId}
                                title="删除用例"
                                type="text"
                                shape="circle"
                                size="small"
                                className="action-btn-delete shrink-0"
                                operation="delete"
                                iconOnly
                                danger
                                aria-label={`删除用例 ${item.name}`}
                                loading={deleteCaseMutation.isPending && deleteCaseMutation.variables === item.caseId}
                              />
                            </Tooltip>
                          </Popconfirm>
                        </div> : <span className="pointer-events-none absolute right-2 top-2 inline-flex h-[18px] min-w-[18px] shrink-0 items-center justify-center rounded-full bg-app-surface-hover px-1.5 font-mono text-[10px] text-app-surface-text-muted">{steps.length}</span>}
                      </div>
                      {collapsed ? null : <div className="ml-4 mt-1 grid min-w-0 gap-0.5 border-l border-app-surface-border pl-2.5">
                        {steps.length === 0 ? <div className="px-2 py-1.5 text-[11px] text-app-surface-text-muted">还没有步骤</div> : steps.map((step, stepIndex) => {
                          const activeStep = selected && selectedStepIndex === stepIndex
                          return <button
                            key={`${item.caseId}-${stepIndex}`}
                            type="button"
                            disabled={contractView === 'yaml'}
                            onClick={() => selectStep(item.caseId, stepIndex)}
                            className={`${workbenchStyles.stepRow} ${activeStep ? workbenchStyles.stepRowActive : ''} flex w-full min-w-0 items-center gap-2 bg-transparent px-2 py-1.5 text-left disabled:cursor-default disabled:opacity-60`}
                          >
                            {step.chainId && <span className="truncate text-xs text-app-surface-text-muted">{step.chainId}</span>}
                            <MethodBadge method={step.method} className="shrink-0" />
                            <span className="min-w-0 flex-1">
                              <span className={`block truncate text-xs ${activeStep ? 'font-semibold text-app-accent' : 'text-app-surface-text'}`}>{step.name || '未命名接口'}</span>
                              <span className="block truncate font-mono text-[10.5px] text-app-surface-text-muted">{step.path || '/'}</span>
                            </span>
                          </button>
                        })}
                        {selected && !form?.load.chains ? <button
                          type="button"
                          disabled={!canWrite || contractView === 'yaml'}
                          onClick={addStep}
                          className="mt-0.5 inline-flex items-center gap-1 rounded-md border-0 bg-transparent px-2 py-1 text-left text-[11.5px] text-app-surface-text-muted transition-colors hover:bg-app-surface-hover hover:text-app-accent disabled:cursor-not-allowed disabled:opacity-50"
                        >
                          <PlusOutlined className="text-[10px]" /> 添加步骤
                        </button> : null}
                      </div>}
                    </div>
                  })}
                  {visibleCases.length === 0 ? <div className="rounded-lg border border-dashed border-app-surface-border px-3 py-5 text-center text-xs text-app-surface-text-muted">{suite.cases.length === 0 ? '还没有用例。' : '没有匹配的用例。'}</div> : null}
                </div>
                </div>
                <div className={`${workbenchStyles.treeFooter} flex-none p-2.5`}>
                  <ProjectActionButton
                    action="write"
                    projectId={projectId}
                    className={`${workbenchStyles.addCaseButton} w-full`}
                    size="small"
                    operation="create"
                    onClick={() => setCreateCaseOpen(true)}
                  >
                    添加用例
                  </ProjectActionButton>
                </div>
              </aside>

              <div className="flex min-h-0 min-w-0 flex-col">
                {!activeCase ? <Card size="small">
                  <Empty
                    image={<AppstoreOutlined />}
                    description={<Space orientation="vertical" size={4}>
                      <Text strong>当前测试集还没有性能用例</Text>
                      <Text type="secondary">新增一条用例后，为它选择一个负载模型，再添加要串联执行的 API 步骤。</Text>
                    </Space>}
                  >
                    <ProjectActionButton action="write" projectId={projectId} type="primary" operation="create" onClick={() => setCreateCaseOpen(true)}>
                      新增用例
                    </ProjectActionButton>
                  </Empty>
                </Card> : <div className={`${workbenchStyles.workbenchPanel} flex min-h-0 flex-1 flex-col overflow-hidden`}>
                  <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
                    {!current ? <div className="grid flex-1 place-items-center p-6"><Empty description="用例加载中..." /></div> : contractView === 'yaml' ? <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
                      <div className="flex flex-none flex-wrap items-center justify-between gap-3 border-b border-[var(--app-surface-divider)] px-4 py-3">
                        <span className="inline-flex min-w-0 items-center gap-2 text-xs">
                          <span className="font-semibold text-app-surface-text">运行契约</span>
                          <span className="truncate text-app-surface-text-muted">{activeCase.name} · 只读，用于排查与 Worker 契约对照</span>
                        </span>
                        <PerfContractToggle value={contractView} onChange={setContractView} />
                      </div>
                      <div className="min-h-0 flex-1 p-4 [&_.json-editor-shell]:h-full [&_.json-editor-shell]:rounded-none [&_.json-editor-shell]:border-0 [&_.json-editor-shell]:bg-transparent [&_.json-editor-shell]:focus-within:shadow-none [&_.json-editor-wrap]:h-full">
                        <TextCodeEditor value={current.yaml} readOnly language="yaml" height="100%" ariaLabel="内部运行契约" />
                      </div>
                    </div> : activeForm && selectedStep && selectedStepIndex !== null ? <PerfStepEditor
                      className="flex-1 rounded-none border-0"
                      step={selectedStep}
                      stepIndex={selectedStepIndex}
                      stepCount={activeForm.steps.length}
                      chainBounds={[activeForm.steps[selectedStepIndex-1]?.chainId !== selectedStep.chainId, activeForm.steps[selectedStepIndex+1]?.chainId !== selectedStep.chainId]}
                      variables={variablesBeforeStep(activeForm.steps, selectedStepIndex)}
                      projectId={projectId}
                      environmentName={selectedEnvironment?.name}
                      environmentBaseUrl={selectedEnvironment?.baseUrl}
                      canWrite={canWrite}
                      dirty={dirty}
                      saving={writeBlocked}
                      errors={errors}
                      errorsAlert={formErrorsAlert}
                      onBack={backToCase}
                      onMove={moveSelectedStep}
                      onDelete={removeSelectedStep}
                      onCancel={resetCase}
                      onSave={saveCase}
                      onChange={updateSelectedStep}
                    /> : activeForm ? <>
                      <div className="flex flex-none flex-wrap items-center justify-between gap-3 border-b border-[var(--srf-divider)] px-4 py-2.5">
                        <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2.5">
                          <Input
                            className={`${editorTitleStyles.titleInput} max-w-[360px] flex-1`}
                            aria-label="用例名称"
                            placeholder="输入用例名称"
                            value={activeForm.name}
                            status={activeForm.name.trim() ? undefined : 'error'}
                            disabled={!canWrite}
                            onChange={(event) => applyForm({ ...activeForm, name: event.target.value })}
                          />
                          {dirty ? <Tag color="warning" className="m-0">有未保存修改</Tag> : null}
                        </div>
                        <Space size={6} wrap>
                          <PerfContractToggle value={contractView} onChange={setContractView} />
                          <Button
                            size="small"
                            onClick={resetCase}
                            disabled={!dirty}
                          >
                            取消
                          </Button>
                          <ProjectActionButton
                            action="write"
                            projectId={projectId}
                            size="small"
                            type="primary"
                            operation="save"
                            icon={<SaveOutlined />}
                            disabled={!dirty || errors.length > 0 || writeBlocked}
                            loading={saving}
                            onClick={saveCase}
                          >
                            保存用例
                          </ProjectActionButton>
                        </Space>
                      </div>
                      {formErrorsAlert ? <div className="flex-none border-b border-[var(--app-surface-divider)] px-4 py-3">{formErrorsAlert}</div> : null}
                      <div className="min-h-0 flex-1 overflow-auto">
                        {!activeForm.load.chains && <PerfLoadModelForm
                          value={activeForm.load}
                          stepCount={activeForm.steps.length}
                          disabled={!canWrite}
                          onChange={load => applyForm({ ...activeForm, load })}
                        />}
                        <PerfMixedEditor form={activeForm} disabled={!canWrite} onChange={applyForm} />
                        <div className="border-t border-[var(--app-surface-divider)]" />
                        <PerfCaseDataSection
                          projectId={projectId ?? ''}
                          value={activeForm}
                          dataFiles={activeCase.dataFiles}
                          disabled={!canWrite}
                          uploading={uploading}
                          uploadProps={uploadProps}
                          removingFileId={write?.type === 'remove' ? write.fileId : undefined}
                          onChange={applyForm}
                          onDownload={file => void downloadFile(file)}
                          onRemoveFile={file => removeFile(file.fileId)}
                          onSelectVersion={(file, replaceFileId) => void attach(file, replaceFileId)}
                        />
                      </div>
                    </> : <div className="p-4">
                      <Alert
                        showIcon
                        type="error"
                        title="当前性能用例 YAML 无法解析"
                        description="表单无法读取 steps / load / data。请切换到 YAML 查看运行契约。"
                        className="mb-3"
                      />
                      <PerfContractToggle value={contractView} onChange={setContractView} />
                    </div>}
                  </div>
                  <PerfCaseConsoleDock caseId={activeCaseId} canExecute={canExecute} caseRuns={caseRuns} />
                </div>}
              </div>

            </div>
          </> : null}
        </section>
      </div>

      <CaseInvalidationModal
        open={caseStatusOpen}
        scopeLabel={`${suite?.name ?? '当前性能测试集'} · ${suite?.cases.length ?? 0} 条用例`}
        cases={(suite?.cases ?? []).map((item) => ({
          id: item.caseId,
          name: item.name,
          invalidatedAt: item.invalidatedAt,
        }))}
        canWrite={canWrite && Boolean(projectId)}
        pending={batchInvalidateCasesMutation.isPending}
        onClose={() => setCaseStatusOpen(false)}
        onSubmit={(caseIds, invalidated) =>
          batchInvalidateCasesMutation.mutate({ caseIds, invalidated })
        }
      />
      <PerfSuiteRunOverlays
        projectId={projectId}
        suite={suite}
        activeCase={activeCase}
        resolvedEnvironmentId={resolvedEnvironmentId}
        canExecute={canExecute}
        runOpen={runOpen}
        caseRunOpen={caseRunOpen}
        createCaseOpen={createCaseOpen}
        createCasePending={createCaseMutation.isPending}
        createCaseForm={createCaseForm}
        onCloseRun={() => setRunOpen(false)}
        onCloseCaseRun={() => setCaseRunOpen(false)}
        onCloseCreateCase={() => { setCreateCaseOpen(false); createCaseForm.resetFields() }}
        onSubmitCreateCase={(values) => createCaseMutation.mutate(values)}
        onManageEnvironments={() => setEnvironmentDrawerOpen(true)}
        onManageMonitoring={() => navigate('/base-services?tab=monitoring')}
        suiteRuns={suiteRuns}
        caseRuns={caseRuns}
      />
      <EnvironmentDrawer
        open={environmentDrawerOpen}
        projectId={projectId}
        kind="perf"
        currentEnvironmentId={resolvedEnvironmentId}
        onClose={() => setEnvironmentDrawerOpen(false)}
        onSelectEnvironment={(environmentId) => setSelectedEnvironmentId(environmentId ?? '')}
      />
    </div>
  </ProjectAccessScope>
}
