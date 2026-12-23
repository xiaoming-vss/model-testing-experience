from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from testing_agent.db.base import Base, CreatedAt, IdPk, UpdatedAt


class UiCaseFunctionLink(Base):
    __tablename__ = "ui_case_function_links"
    __table_args__ = (
        UniqueConstraint("ui_case_id", "function_case_id", name="uk_ui_fc_link"),
        Index("idx_ui_fc_link_fc", "function_case_id"),
        Index("idx_ui_fc_link_project", "project_id"),
        CheckConstraint("coverage IN ('full', 'partial')", name="coverage"),
        CheckConstraint("source IN ('generated', 'manual')", name="source"),
        {"comment": "UI 用例对正式功能用例的自动化覆盖绑定"},
    )
    id: Mapped[IdPk] = mapped_column(comment="数据库内部主键")
    link_id: Mapped[str] = mapped_column(String(64), unique=True, comment="覆盖绑定业务标识")
    project_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        comment="所属项目业务标识",
    )
    ui_case_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("ui_test_cases.case_id", ondelete="CASCADE"),
        comment="UI 用例业务标识",
    )
    function_case_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("function_test_cases.case_id", ondelete="CASCADE"),
        comment="功能用例业务标识",
    )
    coverage: Mapped[str] = mapped_column(
        String(16), comment="覆盖程度：full 完全覆盖，partial 部分覆盖"
    )
    source: Mapped[str] = mapped_column(
        String(16), comment="绑定来源：generated 生成导入，manual 手工绑定"
    )
    limitations: Mapped[str] = mapped_column(String(1000), default="", comment="自动化覆盖限制说明")
    synced_function_hash: Mapped[str] = mapped_column(
        String(64), default="", comment="绑定或复核时功能用例标题、内容及失效状态的 SHA-256 摘要"
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), comment="最近人工复核时间（UTC），未复核时为空"
    )
    created_at: Mapped[CreatedAt] = mapped_column(comment="记录创建时间（UTC）")
    updated_at: Mapped[UpdatedAt] = mapped_column(comment="记录最后更新时间（UTC）")
