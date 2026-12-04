import { ApiError } from '@/shared/api/request'
import { apiInterfaceMatch, type ExtractionTarget, type MatchConfirmScope, type MatchDraftChange } from './apiInterfaceMatch.api'

type Connection = { connectionId: string }
type DraftIdentity = { runId: string; expectedDraftRevision: number }
export type MatchCommand =
  | { kind: 'start'; body: Connection }
  | { kind: 'retry'; runId: string; body: Connection & { reason: 'match_failed' | 'refresh_sources' } }
  | { kind: 'update'; runId: string; body: MatchDraftChange & Pick<DraftIdentity, 'expectedDraftRevision'> }
  | { kind: 'confirm'; runId: string; body: Connection & MatchConfirmScope & { candidateId: string; expectedDraftRevision: number } }
  | { kind: 'retryExtraction'; runId: string; candidateId: string; confirmationId: string; firstAttemptId: string; body: Connection & { failedAttemptId: string } }

export function isFinalMatchError(error: unknown) {
  return error instanceof ApiError && [400, 401, 403, 404, 405, 409, 410, 412, 422].includes(error.status)
}

export async function runMatchCommand(requirementId: string, command: MatchCommand, requestId: string): Promise<ExtractionTarget | undefined> {
  switch (command.kind) {
    case 'start':
      await apiInterfaceMatch.start(requirementId, { ...command.body, requestId })
      return
    case 'retry':
      await apiInterfaceMatch.retry(requirementId, command.runId, { ...command.body, requestId })
      return
    case 'update':
      await apiInterfaceMatch.update(requirementId, command.runId, { ...command.body, requestId })
      return
    case 'confirm': {
      const receipt = await apiInterfaceMatch.confirm(requirementId, command.runId, { ...command.body, requestId })
      return { attemptId: receipt.extractionAttemptId, confirmationId: receipt.confirmationId }
    }
    case 'retryExtraction': {
      const receipt = await apiInterfaceMatch.retryExtraction(requirementId, command.confirmationId, { ...command.body, requestId },
        { runId: command.runId, candidateId: command.candidateId, firstAttemptId: command.firstAttemptId })
      return { attemptId: receipt.extractionAttemptId, confirmationId: receipt.confirmationId }
    }
  }
}
