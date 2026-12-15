import { Alert, Button, Form, Input, Modal, Space } from 'antd'
import type { FormInstance } from 'antd'
import type { PerfSuite, PerfSuiteCase } from '../types'
import type { usePerfCaseRuns } from '../hooks/usePerfCaseRuns'
import type { usePerfSuiteRunModals } from '../hooks/usePerfSuiteRunModals'
import { PerfCaseRunHistoryModal } from './PerfCaseRunHistoryModal'
import { PerfSuiteRunHistoryModal } from './PerfSuiteRunHistoryModal'
import { PerfSuiteRunReportModal } from './PerfSuiteRunReportModal'
import { perfLogActionsRowClass } from '../utils/perfRunView'
import { StartPerfRunModal } from './StartPerfRunModal'

type Props = {
  projectId?: string
  suite?: PerfSuite
  activeCase?: PerfSuiteCase
  resolvedEnvironmentId?: string
  canExecute: boolean
  runOpen: boolean
  caseRunOpen: boolean
  createCaseOpen: boolean
  createCasePending: boolean
  createCaseForm: FormInstance<{ name: string }>
  onCloseRun: () => void
  onCloseCaseRun: () => void
  onCloseCreateCase: () => void
  onSubmitCreateCase: (values: { name: string }) => void
  onManageEnvironments: () => void
  onManageMonitoring: () => void
  suiteRuns: ReturnType<typeof usePerfSuiteRunModals>
  caseRuns: ReturnType<typeof usePerfCaseRuns>
}

export function PerfSuiteRunOverlays({
  projectId,
  suite,
  activeCase,
  resolvedEnvironmentId,
  canExecute,
  runOpen,
  caseRunOpen,
  createCaseOpen,
  createCasePending,
  createCaseForm,
  onCloseRun,
  onCloseCaseRun,
  onCloseCreateCase,
  onSubmitCreateCase,
  onManageEnvironments,
  onManageMonitoring,
  suiteRuns,
  caseRuns,
}: Props) {
  const historyCase = suite?.cases.find((item) => item.caseId === caseRuns.historyCaseId)

  return (
    <>
      <Modal
        title="新增性能用例"
        open={createCaseOpen}
        onCancel={onCloseCreateCase}
        destroyOnHidden
        width={520}
        footer={<Space className={perfLogActionsRowClass}>
          <Button onClick={onCloseCreateCase}>取消</Button>
          <Button type="primary" loading={createCasePending} onClick={() => createCaseForm.submit()}>
            创建并编辑
          </Button>
        </Space>}
      >
        <Alert
          type="info"
          showIcon
          title="新用例会加入当前测试集的执行顺序末尾"
          description="创建后可在工作台直接编辑负载模型、API 步骤和数据文件。"
          className="mb-3"
        />
        <Form form={createCaseForm} layout="vertical" onFinish={onSubmitCreateCase}>
          <Form.Item label="用例名称" name="name" rules={[{ required: true, whitespace: true, message: '请填写用例名称' }]}>
            <Input maxLength={120} placeholder="例如：登录后查询订单" />
          </Form.Item>
        </Form>
      </Modal>

      <StartPerfRunModal
        open={runOpen}
        projectId={projectId}
        target={suite ? { kind: 'suite', suite } : null}
        defaultEnvironmentId={resolvedEnvironmentId}
        onClose={onCloseRun}
        onStarted={(run) => {
          onCloseRun()
          if ('suiteRunId' in run) suiteRuns.handleStarted(run)
        }}
        onManageEnvironments={() => { onCloseRun(); onManageEnvironments() }}
        onManageMonitoring={() => { onCloseRun(); onManageMonitoring() }}
      />

      <StartPerfRunModal
        open={caseRunOpen}
        projectId={projectId}
        target={activeCase ? { kind: 'case', caseItem: activeCase } : null}
        defaultEnvironmentId={resolvedEnvironmentId}
        onClose={onCloseCaseRun}
        onStarted={(run) => {
          onCloseCaseRun()
          if ('runId' in run) caseRuns.handleStarted(run)
        }}
        onManageEnvironments={() => { onCloseCaseRun(); onManageEnvironments() }}
        onManageMonitoring={() => { onCloseCaseRun(); onManageMonitoring() }}
      />

      <PerfSuiteRunHistoryModal
        open={suiteRuns.historyOpen}
        suiteName={suite?.name}
        statusFilter={suiteRuns.statusFilter}
        onStatusFilterChange={suiteRuns.setStatusFilter}
        onClose={() => suiteRuns.setHistoryOpen(false)}
        query={suiteRuns.historyQuery}
        runs={suiteRuns.historyRuns}
        total={suiteRuns.historyTotal}
        onSelectRun={suiteRuns.openReportFromHistory}
      />

      <PerfSuiteRunReportModal
        open={suiteRuns.reportOpen}
        canStop={canExecute}
        stopping={suiteRuns.stopMutation.isPending}
        refreshing={suiteRuns.reportQuery.isFetching}
        query={suiteRuns.reportQuery}
        run={suiteRuns.reportQuery.data ?? null}
        onClose={suiteRuns.closeReport}
        onBackToHistory={() => {
          suiteRuns.closeReport()
          suiteRuns.setHistoryOpen(true)
        }}
        onRefresh={() => void suiteRuns.reportQuery.refetch()}
        onStop={() => {
          if (suiteRuns.selectedSuiteRunId) suiteRuns.stopMutation.mutate(suiteRuns.selectedSuiteRunId)
        }}
      />

      <PerfCaseRunHistoryModal
        open={caseRuns.historyOpen}
        caseName={historyCase?.name}
        selectedRunId={caseRuns.consoleRunId}
        statusFilter={caseRuns.historyStatus}
        onStatusFilterChange={caseRuns.setHistoryStatus}
        onClose={() => caseRuns.setHistoryOpen(false)}
        query={caseRuns.historyQuery}
        runs={caseRuns.historyRuns}
        total={caseRuns.historyTotal}
        onSelectForConsole={caseRuns.selectForConsole}
      />
    </>
  )
}
