from datetime import datetime
from typing import Literal

from pydantic import Field

from testing_agent.schemas.stored_file import FileData


class TestDataPublication(FileData, extra="forbid"):
    file_id: str = Field(min_length=1, max_length=64)
    asset_id: str | None = Field(default=None, min_length=1, max_length=64)


class TestDataFileVersion(FileData):
    file_id: str
    filename: str
    content_type: str
    size: int
    number: int
    uploaded_at: datetime


class TestDataAsset(FileData):
    asset_id: str
    name: str
    latest: TestDataFileVersion


class TestDataReference(FileData):
    domain: Literal["api", "ui", "perf"]
    case_id: str
    case_name: str
    suite_id: str | None
    location: str
    version: int


class TestDataDetail(TestDataAsset):
    versions: list[TestDataFileVersion]
    references: list[TestDataReference]


class TestDataPage(FileData):
    items: list[TestDataAsset]
    total: int


class TestDataPublished(FileData):
    asset_id: str
    version: TestDataFileVersion
