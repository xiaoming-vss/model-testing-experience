from __future__ import annotations

from fastapi import APIRouter

from testing_agent.modules.ui_testing.handlers.ui_test_case import (
    batch_invalidate_ui_cases,
    bind_function,
    create_ui_case,
    delete_ui_case,
    edit_function_link,
    get_ui_case,
    import_ui_cases,
    list_ui_cases,
    review_function_link,
    summary_ui_cases,
    unbind_function,
    update_ui_case,
)
from testing_agent.modules.ui_testing.handlers.ui_test_suite import (
    add_suite_items,
    create_project_ui_suite,
    delete_ui_suite,
    get_ui_suite,
    list_project_ui_suites,
    list_suite_items,
    order_suite_items,
    patch_suite_item,
    remove_suite_item,
    update_ui_suite,
)
from testing_agent.schemas.case_lifecycle import CaseInvalidationResponse
from testing_agent.schemas.common import ApiResponse, EmptyData, ListResponse
from testing_agent.schemas.ui_test_case import (
    UiCaseDetailResponse,
    UiCaseFunctionLinkView,
    UiCaseImportResponse,
    UiCasePage,
    UiCaseSummary,
    UiItemsAdded,
    UiItemsResponse,
    UiSuiteItemView,
)
from testing_agent.schemas.ui_test_suite import UiSuiteResponse

router = APIRouter()

router.post(
    "/projects/{project_id}/ui-test-suites",
    response_model=ApiResponse[UiSuiteResponse],
)(create_project_ui_suite)
router.get(
    "/projects/{project_id}/ui-test-suites",
    response_model=ApiResponse[ListResponse[UiSuiteResponse]],
)(list_project_ui_suites)
router.get("/ui-test-suites/{suite_id}", response_model=ApiResponse[UiSuiteResponse])(get_ui_suite)
router.patch("/ui-test-suites/{suite_id}", response_model=ApiResponse[UiSuiteResponse])(
    update_ui_suite
)
router.delete("/ui-test-suites/{suite_id}", response_model=ApiResponse[EmptyData])(delete_ui_suite)
router.post(
    "/projects/{project_id}/ui-test-cases/batch-invalidation",
    response_model=ApiResponse[CaseInvalidationResponse],
)(batch_invalidate_ui_cases)
router.get("/ui-test-cases/{case_id}", response_model=ApiResponse[UiCaseDetailResponse])(
    get_ui_case
)
router.patch("/ui-test-cases/{case_id}", response_model=ApiResponse[UiCaseDetailResponse])(
    update_ui_case
)
router.delete("/ui-test-cases/{case_id}", response_model=ApiResponse[EmptyData])(delete_ui_case)
router.post(
    "/projects/{project_id}/ui-test-cases", response_model=ApiResponse[UiCaseDetailResponse]
)(create_ui_case)
router.get("/projects/{project_id}/ui-test-cases", response_model=ApiResponse[UiCasePage])(
    list_ui_cases
)
router.post(
    "/projects/{project_id}/ui-test-cases/import", response_model=ApiResponse[UiCaseImportResponse]
)(import_ui_cases)
router.get(
    "/projects/{project_id}/ui-test-cases/summary", response_model=ApiResponse[UiCaseSummary]
)(summary_ui_cases)
router.post(
    "/ui-test-cases/{case_id}/function-links", response_model=ApiResponse[UiCaseFunctionLinkView]
)(bind_function)
router.patch(
    "/ui-test-cases/{case_id}/function-links/{link_id}",
    response_model=ApiResponse[UiCaseFunctionLinkView],
)(edit_function_link)
router.post(
    "/ui-test-cases/{case_id}/function-links/{link_id}/review",
    response_model=ApiResponse[UiCaseFunctionLinkView],
)(review_function_link)
router.delete(
    "/ui-test-cases/{case_id}/function-links/{link_id}", response_model=ApiResponse[EmptyData]
)(unbind_function)
router.get(
    "/ui-test-suites/{suite_id}/items", response_model=ApiResponse[ListResponse[UiSuiteItemView]]
)(list_suite_items)
router.post("/ui-test-suites/{suite_id}/items", response_model=ApiResponse[UiItemsAdded])(
    add_suite_items
)
router.put("/ui-test-suites/{suite_id}/items/order", response_model=ApiResponse[UiItemsResponse])(
    order_suite_items
)
router.patch(
    "/ui-test-suites/{suite_id}/items/{item_id}", response_model=ApiResponse[UiSuiteItemView]
)(patch_suite_item)
router.delete("/ui-test-suites/{suite_id}/items/{item_id}", response_model=ApiResponse[EmptyData])(
    remove_suite_item
)
