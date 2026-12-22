"""Translate only known business keys at the outer write boundary."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

# transaction-bound: handle unique violations at flush as well as commit.
from sqlalchemy.exc import IntegrityError

from testing_agent.core.errors import (
    AppError,
    ErrFunctionTestSuiteNameAlreadyUse,
    ErrProjectNameAlreadyUse,
    ErrRequirementNameAlreadyUse,
    ErrSprintNameAlreadyUse,
)
from testing_agent.repositories.base import BaseRepository

_KEYS = (
    ("uk_project_user_name", "projects.user_id, projects.name", ErrProjectNameAlreadyUse),
    ("uk_sprint_project_name", "sprints.project_id, sprints.name", ErrSprintNameAlreadyUse),
    (
        "uk_requirement_sprint_name",
        "requirements.sprint_id, requirements.name",
        ErrRequirementNameAlreadyUse,
    ),
    (
        "uk_function_suite_requirement_name",
        "function_test_suites.requirement_id, function_test_suites.name",
        ErrFunctionTestSuiteNameAlreadyUse,
    ),
)


def name_conflict(exc: IntegrityError) -> AppError | None:
    if exc.orig is None:
        return None
    detail = str(exc.orig)
    mysql_key = ""
    if len(exc.orig.args) == 2 and exc.orig.args[0] == 1062:
        mysql_key = str(exc.orig.args[1]).rpartition(" for key ")[2].strip("'").split(".")[-1]
    for constraint, columns, error in _KEYS:
        if detail == f"UNIQUE constraint failed: {columns}" or mysql_key == constraint:
            return error()
    return None


@asynccontextmanager
async def rollback_on_name_conflict(repository: BaseRepository) -> AsyncIterator[None]:
    """Only the top-level writer may use this around its own transaction."""
    try:
        yield
    except IntegrityError as exc:
        await repository.rollback()
        error = name_conflict(exc)
        if error is None:
            raise
        raise error from exc
