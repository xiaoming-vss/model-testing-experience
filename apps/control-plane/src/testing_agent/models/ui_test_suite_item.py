from __future__ import annotations

from sqlalchemy import (
    Boolean,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from testing_agent.db.base import Base, CreatedAt, IdPk, UpdatedAt


class UiTestSuiteItem(Base):
    __tablename__ = "ui_test_suite_items"
    __table_args__ = (
        UniqueConstraint("suite_id", "case_id", name="uk_ui_suite_item_case"),
        Index("idx_ui_suite_item_order", "suite_id", "order_no", "id"),
        Index("idx_ui_suite_item_case", "case_id"),
        {"comment": "UI 测试集内有序用例引用与启停设置"},
    )
    id: Mapped[IdPk] = mapped_column(comment="数据库内部主键")
    item_id: Mapped[str] = mapped_column(String(64), unique=True, comment="测试集引用条目业务标识")
    suite_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("ui_test_suites.suite_id", ondelete="CASCADE"),
        comment="所属测试集业务标识",
    )
    case_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("ui_test_cases.case_id", ondelete="CASCADE"),
        comment="引用的 UI 用例业务标识",
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, comment="是否启用")
    order_no: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, comment="执行或展示顺序"
    )
    created_at: Mapped[CreatedAt] = mapped_column(comment="记录创建时间（UTC）")
    updated_at: Mapped[UpdatedAt] = mapped_column(comment="记录最后更新时间（UTC）")
