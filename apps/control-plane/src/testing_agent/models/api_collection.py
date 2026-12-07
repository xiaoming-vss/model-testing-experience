from __future__ import annotations

from typing import Any

from sqlalchemy import JSON, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from testing_agent.db.base import Base, CreatedAt, IdPk, UpdatedAt


class ApiCollection(Base):
    __tablename__ = "api_collections"
    __table_args__ = (
        UniqueConstraint("project_id", "name", name="uk_api_collection_project_name"),
        Index("idx_api_collections_project_updated", "project_id", "updated_at"),
        Index("idx_api_collections_effective_import", "effective_import_id"),
        {"comment": "项目级 API 测试集，可选关联来源需求"},
    )
    id: Mapped[IdPk] = mapped_column(comment="数据库内部主键")
    collection_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, comment="API 集合业务标识"
    )
    project_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("projects.project_id", name="fk_api_collections_project"),
        nullable=False,
        comment="所属项目业务标识，决定权限、生命周期和名称唯一性",
    )
    requirement_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey(
            "requirements.requirement_id",
            name="fk_api_collections_requirement",
            ondelete="SET NULL",
        ),
        nullable=True,
        comment="可选关联的来源需求业务标识；空值表示项目级测试集",
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False, comment="API 测试集名称")
    description: Mapped[str] = mapped_column(
        String(512), nullable=False, default="", comment="业务描述"
    )
    effective_import_id: Mapped[str | None] = mapped_column(
        String(64), nullable=True, comment="当前正式来源的审核版本或独立候选导入记录业务标识"
    )
    scenario_plan_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSON(none_as_null=True),
        nullable=True,
        comment="已导入的冻结 API 场景来源与有序执行计划；空值为普通集合",
    )
    created_at: Mapped[CreatedAt] = mapped_column(comment="记录创建时间（UTC）")
    updated_at: Mapped[UpdatedAt] = mapped_column(comment="记录最后更新时间（UTC）")
