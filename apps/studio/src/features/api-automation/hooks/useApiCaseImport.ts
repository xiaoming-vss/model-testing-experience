import { useQueryClient } from '@tanstack/react-query'
import { api } from '@/services/api'
import { useYamlCaseImport } from '@/shared/hooks/useYamlCaseImport'
import { message } from '@/shared/utils/feedback'

export function useApiCaseImport({ collectionId }: { collectionId: string }) {
  const queryClient = useQueryClient()
  const {
    importMutation: importApiCasesMutation,
    submitCaseImport: handleImportApiCases,
    ...importState
  } = useYamlCaseImport({
    targetId: collectionId,
    generatedFileName: `collection-${collectionId || 'cases'}.yaml`,
    onUpload: ({ file, filename }) => api.importApiCases(collectionId, file, filename),
    onSuccess: (result) => {
      message.success(
        `导入成功：${result.importedCaseCount ?? 0} 条用例，${result.importedExtractRuleCount ?? 0} 条提取规则，${result.importedAssertRuleCount ?? 0} 条断言规则`,
      )
      queryClient.invalidateQueries({ queryKey: ['apiCases', collectionId] })
    },
  })

  return {
    ...importState,
    importApiCasesMutation,
    handleImportApiCases,
  } as const
}
