from testing_agent.db.base import Base
from testing_agent.models.agent import (
    AgentAction,
    AgentAudit,
    AgentCandidateCheck,
    AgentCreationReceipt,
    AgentDevice,
    AgentGenerationRun,
    AgentGrant,
)
from testing_agent.models.ai_execution import AiExecution
from testing_agent.models.ai_generate_import import AiGenerateImport, AiGenerateImportRequest
from testing_agent.models.ai_generate_task import AiGenerateTask
from testing_agent.models.ai_generation_attempt import AiGenerationAttempt
from testing_agent.models.ai_generation_stage import AiGenerationStage
from testing_agent.models.api_assert_rule import ApiAssertRule
from testing_agent.models.api_case import ApiCase
from testing_agent.models.api_case_run import ApiCaseRun
from testing_agent.models.api_collection import ApiCollection
from testing_agent.models.api_collection_run import ApiCollectionRun, ApiCollectionRunItem
from testing_agent.models.api_environment import ApiEnvironment
from testing_agent.models.api_environment_var import ApiEnvironmentVar
from testing_agent.models.api_extract_rule import ApiExtractRule
from testing_agent.models.api_interface import ApiInterface
from testing_agent.models.api_interface_match import (
    ApiInterfaceMatchConfirmation,
    ApiInterfaceMatchReceipt,
    ApiInterfaceMatchRun,
)
from testing_agent.models.api_interface_requirement import ApiInterfaceRequirement
from testing_agent.models.auth_runtime import AuthRuntime
from testing_agent.models.bug import Bug
from testing_agent.models.bug_activity import BugActivity
from testing_agent.models.bug_zentao_attachment import BugZentaoAttachment
from testing_agent.models.bug_zentao_push import BugZentaoPush
from testing_agent.models.bug_zentao_sync_baseline import BugZentaoSyncBaseline
from testing_agent.models.case_visualization import (
    TestOrderEntryVisualization,
    TestOrderVisualizationBatch,
)
from testing_agent.models.file_verification import FileVerification
from testing_agent.models.function_case_push import (
    FunctionCasePushOperation,
    FunctionCasePushRequest,
    FunctionCaseRemoteIdentity,
)
from testing_agent.models.function_test_case import FunctionTestCase
from testing_agent.models.function_test_suite import FunctionTestSuite
from testing_agent.models.generation_candidates import (
    AiGenerationCandidate,
    AiGenerationReviewReceipt,
    AiGenerationStageContent,
    RequirementGenerationChain,
)
from testing_agent.models.integration_connection import IntegrationConnection
from testing_agent.models.integration_job import (
    IntegrationClaimReceipt,
    IntegrationJob,
    IntegrationJobStep,
    IntegrationRestoreReview,
    IntegrationRuntime,
    IntegrationWorkerPresence,
)
from testing_agent.models.login_rate_limit import LoginRateLimit
from testing_agent.models.monitoring_connection import MonitoringConnection
from testing_agent.models.perf_case import PerfCase
from testing_agent.models.perf_report import PerfReport
from testing_agent.models.perf_run import PerfRun
from testing_agent.models.perf_suite import PerfSuite
from testing_agent.models.perf_suite_run import PerfSuiteRun, PerfSuiteRunItem
from testing_agent.models.project import Project
from testing_agent.models.project_member import ProjectMember
from testing_agent.models.project_skill_space import ProjectSkillSpace
from testing_agent.models.requirement import Requirement
from testing_agent.models.requirement_software_repository import (
    RequirementSoftwareRepository,
)
from testing_agent.models.resource_binding import ResourceBinding
from testing_agent.models.revoked_access_token import RevokedAccessToken
from testing_agent.models.run_archive import ApiDetail, PerfDetail, SuiteDetail, UiDetail
from testing_agent.models.runtime import ProjectDispatch, WorkerNode
from testing_agent.models.shared_service import ServiceAuthorization, SharedService
from testing_agent.models.software_repository import SoftwareRepository
from testing_agent.models.sprint import Sprint
from testing_agent.models.sprint_daily_metrics import SprintDailyMetrics
from testing_agent.models.stored_file import StoredFile
from testing_agent.models.test_data_version import TestDataVersion
from testing_agent.models.test_order import TestOrder
from testing_agent.models.test_order_entry import TestOrderEntry
from testing_agent.models.ui_case_function_link import UiCaseFunctionLink
from testing_agent.models.ui_element import UiElement, UiElementGroup
from testing_agent.models.ui_test_case import UiTestCase
from testing_agent.models.ui_test_case_run import UiTestCaseRun
from testing_agent.models.ui_test_suite import UiTestSuite
from testing_agent.models.ui_test_suite_item import UiTestSuiteItem
from testing_agent.models.ui_test_suite_run import UiTestSuiteRun, UiTestSuiteRunItem
from testing_agent.models.user import User
from testing_agent.models.worker_task import WorkerTask

__all__ = [
    "AgentGenerationRun",
    "AgentDevice",
    "AgentGrant",
    "AgentAction",
    "AgentAudit",
    "AgentCandidateCheck",
    "AgentCreationReceipt",
    "ApiInterfaceMatchConfirmation",
    "ApiInterfaceMatchReceipt",
    "ApiInterfaceMatchRun",
    "UiElement",
    "UiElementGroup",
    "AiGenerationCandidate",
    "AiGenerationReviewReceipt",
    "AiGenerationStageContent",
    "RequirementGenerationChain",
    "TestOrderEntryVisualization",
    "TestOrderVisualizationBatch",
    "FunctionCasePushOperation",
    "FunctionCasePushRequest",
    "FunctionCaseRemoteIdentity",
    "StoredFile",
    "ServiceAuthorization",
    "SharedService",
    "AiExecution",
    "AiGenerateImport",
    "AiGenerateImportRequest",
    "AiGenerationAttempt",
    "AiGenerationStage",
    "AiGenerateTask",
    "ApiAssertRule",
    "SoftwareRepository",
    "ApiCase",
    "ApiCaseRun",
    "ApiCollection",
    "ApiCollectionRun",
    "ApiCollectionRunItem",
    "ApiEnvironment",
    "ApiEnvironmentVar",
    "ApiExtractRule",
    "ApiInterface",
    "ApiInterfaceRequirement",
    "Base",
    "FileVerification",
    "Bug",
    "BugActivity",
    "BugZentaoAttachment",
    "BugZentaoPush",
    "BugZentaoSyncBaseline",
    "FunctionTestCase",
    "FunctionTestSuite",
    "IntegrationConnection",
    "IntegrationClaimReceipt",
    "IntegrationJob",
    "IntegrationJobStep",
    "IntegrationRuntime",
    "IntegrationRestoreReview",
    "IntegrationWorkerPresence",
    "LoginRateLimit",
    "MonitoringConnection",
    "PerfCase",
    "PerfReport",
    "PerfRun",
    "PerfSuite",
    "PerfSuiteRun",
    "PerfSuiteRunItem",
    "Project",
    "ProjectMember",
    "ProjectSkillSpace",
    "Requirement",
    "RequirementSoftwareRepository",
    "ResourceBinding",
    "RevokedAccessToken",
    "Sprint",
    "SprintDailyMetrics",
    "TestOrder",
    "TestDataVersion",
    "TestOrderEntry",
    "UiTestSuiteItem",
    "UiCaseFunctionLink",
    "UiTestCase",
    "UiTestCaseRun",
    "UiTestSuite",
    "UiTestSuiteRun",
    "UiTestSuiteRunItem",
    "AuthRuntime",
    "User",
    "WorkerTask",
    "WorkerNode",
    "ApiDetail",
    "UiDetail",
    "SuiteDetail",
    "PerfDetail",
    "ProjectDispatch",
]
