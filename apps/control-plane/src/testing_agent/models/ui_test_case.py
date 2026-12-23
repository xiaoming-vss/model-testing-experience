from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.dialects.mysql import JSON
from sqlalchemy.orm import Mapped, mapped_column

from testing_agent.db.base import Base, CreatedAt, IdPk, UpdatedAt


class UiTestCase(Base):
    __tablename__ = "ui_test_cases"
    __table_args__ = (
        UniqueConstraint("project_id", "name", name="uk_ui_case_project_name"),
        Index("idx_ui_test_cases_project_updated", "project_id", "updated_at", "id"),
        Index("idx_ui_test_cases_project_repo", "project_id", "software_repository_id"),
        Index("idx_ui_test_cases_project_req", "project_id", "requirement_id"),
        {"comment": "UI 测试用例及可执行步骤"},
    )
    id: Mapped[IdPk] = mapped_column(comment="数据库内部主键")
    case_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, comment="测试用例业务标识"
    )
    project_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("projects.project_id", ondelete="RESTRICT"),
        comment="所属项目业务标识",
    )
    software_repository_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("software_repositories.software_repository_id", ondelete="SET NULL"),
        comment="可选前端软件仓库业务标识",
    )
    requirement_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("requirements.requirement_id", ondelete="SET NULL"),
        comment="可选来源需求业务标识",
    )
    module: Mapped[str] = mapped_column(String(120), default="", comment="用例所属业务模块")
    name: Mapped[str] = mapped_column(String(120), nullable=False, comment="UI 测试用例名称")
    steps_json: Mapped[list[Any]] = mapped_column(
        JSON, nullable=False, comment="可执行 UI 步骤列表 JSON"
    )
    created_at: Mapped[CreatedAt] = mapped_column(comment="记录创建时间（UTC）")
    updated_at: Mapped[UpdatedAt] = mapped_column(comment="记录最后更新时间（UTC）")
    invalidated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        index=True,
        comment="用例标记失效时间（UTC）；空值表示有效",
    )
