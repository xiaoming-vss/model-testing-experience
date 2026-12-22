import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useMemo, useState } from 'react'

import { useProjectAccess } from '@/domain/projects/hooks/useProjectAccess'
import { api, listItems, type UiMissingVariable } from '@/services/api'
import { formatUiScreenshotPolicy } from '../constants/defaultRunConfig'
import { EMPTY_UI_TEST_CASES } from '../utils/uiTestCaseEditor'

export function useUiCaseSuite(
  suiteId: string,
) {
  const queryClient = useQueryClient()
  const suiteQuery = useQuery({
    queryKey: ['uiTestSuite', suiteId],
    queryFn: () => api.getUiTestSuite(suiteId),
    enabled: Boolean(suiteId),
  })
  const requirementId = suiteQuery.data?.requirementId ?? ''

  const requirementQuery = useQuery({
    queryKey: ['requirement', requirementId],
    queryFn: () => api.getRequirement(requirementId),
    enabled: Boolean(requirementId),
  })

  const sprintId = requirementQuery.data?.sprintId ?? ''

  const sprintQuery = useQuery({
    queryKey: ['sprint', sprintId],
    queryFn: () => api.getSprint(sprintId),
    enabled: Boolean(sprintId),
  })

  // 测试集归属项目，需求/迭代只是可选的来源关联，不能再用它们反推项目。
  const projectId = suiteQuery.data?.projectId ?? ''
  const environmentsQuery = useQuery({
    queryKey: ['testEnvironments', projectId, 'ui'],
    queryFn: () => api.getApiEnvironments(projectId, 'ui'),
    enabled: Boolean(projectId),
  })
  const uiEnvironments = useMemo(() => listItems(environmentsQuery.data), [environmentsQuery.data])
  const [selectedEnvironmentId, setSelectedEnvironmentId] = useState('')
  const [environmentDrawerOpen, setEnvironmentDrawerOpen] = useState(false)
  const [missingVariables, setMissingVariables] = useState<UiMissingVariable[]>([])
  const [missingValues, setMissingValues] = useState<Record<string, string>>({})
  const [lastRunAction, setLastRunAction] = useState<'suite' | 'debug' | ''>('')
  const defaultEnvironmentId = useMemo(
    () => (uiEnvironments.find((item) => item.isDefault) ?? uiEnvironments[0])?.environmentId ?? '',
    [uiEnvironments],
  )
  const resolvedEnvironmentId = selectedEnvironmentId || defaultEnvironmentId
  const environmentVarsQuery = useQuery({
    queryKey: ['apiEnvironmentVars', resolvedEnvironmentId],
    queryFn: () => api.getApiEnvironmentVars(resolvedEnvironmentId),
    enabled: Boolean(resolvedEnvironmentId),
  })
  const environmentVars = useMemo(
    () => listItems(environmentVarsQuery.data),
    [environmentVarsQuery.data],
  )
  // baseUrl 不在变量表里，但它是 UI 运行内置变量，插入弹窗要和它一起展示。
  const pickerEnvironmentVars = useMemo(() => {
    const baseUrl = uiEnvironments.find((item) => item.environmentId === resolvedEnvironmentId)?.baseUrl?.trim()
    if (!baseUrl) return environmentVars
    return [
      {
        envVarId: '__builtin_base_url__',
        environmentId: resolvedEnvironmentId,
        varKey: 'baseUrl',
        value: baseUrl,
        description: '当前环境基础地址',
      },
      ...environmentVars,
    ]
  }, [environmentVars, resolvedEnvironmentId, uiEnvironments])
  const environmentOptions = useMemo(
    () =>
      uiEnvironments
        .map((item) => ({ label: item.name, value: item.environmentId ?? '' }))
        .filter((item) => item.value),
    [uiEnvironments],
  )
  const missingEnvironmentNames = useMemo(
    () =>
      Array.from(
        new Set(
          missingVariables
            .filter((item) => item.kind !== 'builtin' && item.name)
            .map((item) => String(item.name)),
        ),
      ),
    [missingVariables],
  )
  const hasMissingBuiltin = useMemo(
    () => missingVariables.some((item) => item.kind === 'builtin'),
    [missingVariables],
  )

  const { can } = useProjectAccess(projectId)
  const casesQuery = useQuery({
    queryKey: ['uiTestCases', suiteId],
    queryFn: () => api.getUiTestCases(suiteId),
    enabled: Boolean(suiteId),
  })

  const uiTestCases = casesQuery.data ?? EMPTY_UI_TEST_CASES
  const screenshotText = formatUiScreenshotPolicy(suiteQuery.data?.screenshotPolicy)

  return {
    suiteId, queryClient, suiteQuery, requirementId, requirementQuery, sprintId, sprintQuery, projectId,
    environmentsQuery, uiEnvironments, selectedEnvironmentId, setSelectedEnvironmentId,
    environmentDrawerOpen, setEnvironmentDrawerOpen, missingVariables, setMissingVariables,
    missingValues, setMissingValues, lastRunAction, setLastRunAction, defaultEnvironmentId,
    resolvedEnvironmentId, environmentVarsQuery, environmentVars, pickerEnvironmentVars,
    environmentOptions, missingEnvironmentNames, hasMissingBuiltin, can, casesQuery, uiTestCases, screenshotText,
  }
}

export type UiCaseSuite = ReturnType<typeof useUiCaseSuite>
