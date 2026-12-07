from typing import Any

from testing_agent.core.errors import ErrBadRequest, ErrNotFound, dynamic_error
from testing_agent.repositories.test_data import project_version
from testing_agent.repositories.ui_test_case import UiTestCaseRepository
from testing_agent.services.test_data import file_metadata


async def bind_ui_uploads(
    repository: UiTestCaseRepository, project_id: str, steps: list[Any]
) -> list[Any]:
    bound = []
    for index, original in enumerate(steps, 1):
        if not isinstance(original, dict):
            bound.append(original)
            continue
        step = dict(original)
        reference = step.pop("testDataFile", None)
        if step.get("keyword") == "upload_file":
            file_id = reference.get("fileId") if isinstance(reference, dict) else None
            locate = (step.get("locatorType"), step.get("locatorValue"))
            if (
                not isinstance(file_id, str)
                or not file_id.strip()
                or not all(isinstance(value, str) and value.strip() for value in locate)
            ):
                raise dynamic_error(ErrBadRequest, f"步骤 {index} 需要测试文件及文件输入框定位")
            record = await project_version(repository.session, project_id, file_id)
            if record is None:
                raise ErrNotFound()
            version, row = record
            step["testDataFile"] = {**file_metadata(row), "testDataVersion": version.number}
        bound.append(step)
    return bound
