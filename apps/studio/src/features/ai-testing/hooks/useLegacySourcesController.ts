import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { usePaneActive } from '@/shared/ui/paneActivity'
import { configLegacySource, interfaceConfigApi, type LegacySeedSummary } from '../api/interfaceConfig.api'
import { configErrorLabel } from './useInterfaceConfig'
import type { useConfigWorkspace } from './useConfigWorkspace'
import type { LegacySourcesPanel } from '../components/LegacySourcesPanel'

export function useLegacySourcesController({
  requirementId,
  open,
  showInlineAmbiguous,
  workspace,
  onOpenPicker,
}: {
  requirementId: string
  open: boolean
  showInlineAmbiguous: boolean
  workspace: ReturnType<typeof useConfigWorkspace>
  onOpenPicker: () => void
}) {
  const paneActive = usePaneActive()
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(20)
  const enabled = open && paneActive && showInlineAmbiguous
  const query = useQuery({
    queryKey: ['interfaceConfig', requirementId, 'legacySources', page, pageSize],
    queryFn: ({ signal }) => interfaceConfigApi.legacySources(requirementId, page, pageSize, signal),
    enabled,
    retry: false,
  })

  function capture(item: LegacySeedSummary) {
    try {
      workspace.generate({ mode: 'legacy', legacySource: configLegacySource(item), legacyPage: page, legacyPageSize: pageSize })
    } catch (reason) {
      workspace.setLocalError(configErrorLabel(reason))
    }
  }

  const panelProps: Parameters<typeof LegacySourcesPanel>[0] = {
    data: query.data,
    page,
    pageSize,
    loading: query.isPending,
    error: query.error,
    canWrite: workspace.canWrite,
    canGenerate: workspace.canGenerate,
    hasWritePermission: workspace.hasWritePermission,
    unifiedEnabled: Boolean(workspace.slot?.capabilities?.unifiedEnabled),
    matchEnabled: Boolean(workspace.slot?.capabilities?.matchEnabled),
    busy: workspace.busy,
    running: workspace.captureActive,
    onPageChange: (nextPage, nextSize) => { setPage(nextPage); setPageSize(nextSize) },
    onRetry: () => void query.refetch(),
    onCopy: item => void workspace.copyLegacySource(item),
    onCapture: capture,
    onCreateEmpty: () => void workspace.createEmptyCandidate(),
    onOpenLibrary: onOpenPicker,
  }

  return {
    enabled,
    refetch: () => void query.refetch(),
    panelProps,
  }
}
