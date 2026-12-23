import type { QueryClient } from '@tanstack/react-query'

export function refreshCoverage(client: QueryClient) {
  return Promise.all(['uiCase', 'uiCases', 'uiCaseSummary', 'uiSuiteItems', 'caseLibraryCases'].map(key =>
    client.invalidateQueries({ queryKey: [key] })))
}
