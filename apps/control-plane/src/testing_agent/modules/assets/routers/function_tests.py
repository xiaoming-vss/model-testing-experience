from __future__ import annotations

from fastapi import APIRouter

from testing_agent.modules.assets.handlers.function_test_case import (
    batch_delete_function_cases,
    batch_invalidate_function_cases,
    create_function_case,
    delete_function_case,
    get_function_case,
    import_function_cases,
    import_function_cases_to_zentao,
    import_project_function_cases_to_zentao,
    list_function_cases,
    list_project_function_cases,
    preview_function_case_push,
    preview_project_function_case_push,
    reconcile_function_case_push,
    reconcile_project_function_case_push,
    update_function_case,
)
from testing_agent.modules.assets.handlers.function_test_suite import (
    create_function_suite,
    delete_function_suite,
    get_function_suite,
    list_function_suites,
    list_project_function_suites,
    update_function_suite,
)
from testing_agent.schemas.case_lifecycle import CaseInvalidationResponse
from testing_agent.schemas.common import ApiResponse, EmptyData, ListResponse
from testing_agent.schemas.function_test_case import (
    CasePushPreview,
    FunctionCaseImportResponse,
    FunctionCaseLibraryItem,
    FunctionCaseResponse,
    FunctionCasesBatchDeleteResponse,
    FunctionCaseZentaoImportItemResponse,
    FunctionCaseZentaoImportResponse,
)
from testing_agent.schemas.function_test_suite import FunctionSuiteResponse

router = APIRouter()

router.post(
    "/requirements/{requirement_id}/function-test-suites",
    response_model=ApiResponse[FunctionSuiteResponse],
)(create_function_suite)
router.get(
    "/requirements/{requirement_id}/function-test-suites",
    response_model=ApiResponse[ListResponse[FunctionSuiteResponse]],
)(list_function_suites)
router.get(
    "/function-test-suites/{suite_id}",
    response_model=ApiResponse[FunctionSuiteResponse],
)(get_function_suite)
router.patch(
    "/function-test-suites/{suite_id}",
    response_model=ApiResponse[FunctionSuiteResponse],
)(update_function_suite)
router.delete(
    "/function-test-suites/{suite_id}",
    response_model=ApiResponse[EmptyData],
)(delete_function_suite)
router.post(
    "/function-test-suites/{suite_id}/cases",
    response_model=ApiResponse[FunctionCaseResponse],
)(create_function_case)
router.post(
    "/function-test-suites/{suite_id}/cases/import",
    response_model=ApiResponse[FunctionCaseImportResponse],
)(import_function_cases)
router.post(
    "/function-test-suites/{suite_id}/zentao/testcases/import",
    response_model=ApiResponse[FunctionCaseZentaoImportResponse],
)(import_function_cases_to_zentao)
router.get(
    "/function-test-suites/{suite_id}/cases",
    response_model=ApiResponse[ListResponse[FunctionCaseResponse]],
)(list_function_cases)
router.get(
    "/function-test-cases/{case_id}",
    response_model=ApiResponse[FunctionCaseResponse],
)(get_function_case)
router.patch(
    "/function-test-cases/{case_id}",
    response_model=ApiResponse[FunctionCaseResponse],
)(update_function_case)
router.delete(
    "/function-test-cases/{case_id}",
    response_model=ApiResponse[EmptyData],
)(delete_function_case)

router.post(
    "/function-test-suites/{suite_id}/cases/batch-delete",
    response_model=ApiResponse[FunctionCasesBatchDeleteResponse],
)(batch_delete_function_cases)

router.get(
    "/projects/{project_id}/function-test-suites",
    response_model=ApiResponse[ListResponse[FunctionSuiteResponse]],
)(list_project_function_suites)
router.get(
    "/projects/{project_id}/function-test-cases",
    response_model=ApiResponse[ListResponse[FunctionCaseLibraryItem]],
)(list_project_function_cases)
router.post(
    "/projects/{project_id}/function-test-cases/batch-invalidation",
    response_model=ApiResponse[CaseInvalidationResponse],
)(batch_invalidate_function_cases)

router.post(
    "/projects/{project_id}/function-test-cases/zentao/testcases/preview",
    response_model=ApiResponse[CasePushPreview],
)(preview_project_function_case_push)
router.post(
    "/projects/{project_id}/function-test-cases/zentao/testcases/import",
    response_model=ApiResponse[FunctionCaseZentaoImportResponse],
)(import_project_function_cases_to_zentao)
router.post(
    "/projects/{project_id}/function-test-cases/zentao/testcases/operations/{operation_id}/reconcile",
    response_model=ApiResponse[FunctionCaseZentaoImportItemResponse],
)(reconcile_project_function_case_push)


router.post(
    "/function-test-suites/{suite_id}/zentao/testcases/preview",
    response_model=ApiResponse[CasePushPreview],
)(preview_function_case_push)
router.post(
    "/function-test-suites/{suite_id}/zentao/testcases/operations/{operation_id}/reconcile",
    response_model=ApiResponse[FunctionCaseZentaoImportItemResponse],
)(reconcile_function_case_push)
