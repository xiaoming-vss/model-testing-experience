"""Workflow state and immutable scopes for automatic interface matching."""

from typing import Any

from sqlalchemy import JSON, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from testing_agent.db.base import Base, CreatedAt


class ApiInterfaceMatchRun(Base):
    __tablename__ = "api_interface_match_runs"
    __table_args__ = (
        Index("idx_api_match_requirement_created", "requirement_id", "created_at", "run_id"),
        {"comment": "历史接口匹配运行及其只读选择草稿"},
    )

    run_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("ai_generation_attempts.id", ondelete="CASCADE"),
        primary_key=True,
        comment="匹配运行标识，与独立匹配阶段尝试标识相同",
    )
    requirement_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("requirements.requirement_id", ondelete="CASCADE"),
        comment="接口匹配所属需求业务标识",
    )
    previous_run_id: Mapped[str | None] = mapped_column(
        String(64),
        comment="刷新或重试前的匹配运行标识，首次运行为空",
    )
    draft_revision: Mapped[int] = mapped_column(
        default=0, comment="历史选择草稿的版本号，供回放使用"
    )
    draft_json: Mapped[dict[str, Any]] = mapped_column(
        JSON,
        default=dict,
        comment="按动作保存的选择、取消与按场景保存的仓库覆盖复核",
    )
    created_at: Mapped[CreatedAt] = mapped_column(comment="匹配运行创建时间（UTC）")


class ApiInterfaceMatchConfirmation(Base):
    __tablename__ = "api_interface_match_confirmations"
    __table_args__ = {"comment": "确认后的接口生成范围，供生成链与历史来源核验"}

    confirmation_id: Mapped[str] = mapped_column(
        String(64),
        primary_key=True,
        comment="接口匹配确认业务标识，也是生成来源根标识",
    )
    run_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("api_interface_match_runs.run_id", ondelete="CASCADE"),
        unique=True,
        comment="确认所采用的匹配运行标识，每轮至多确认一次",
    )
    candidate_id: Mapped[str] = mapped_column(String(64), comment="确认采用的匹配候选标识")
    confirmed_by: Mapped[str] = mapped_column(String(64), comment="执行确认的用户业务标识")
    first_attempt_id: Mapped[str] = mapped_column(
        String(64), comment="确认原子派发的首次提取尝试标识"
    )
    scope_digest: Mapped[str] = mapped_column(
        String(71), comment="确认范围规范 JSON 的 SHA-256 摘要"
    )
    snapshot_json: Mapped[dict[str, Any]] = mapped_column(
        JSON,
        comment="冻结材料和画像引用、授权仓库、场景动作、接口定义及生成上下文",
    )
    created_at: Mapped[CreatedAt] = mapped_column(comment="确认时间（UTC）")


class ApiInterfaceMatchReceipt(Base):
    __tablename__ = "api_interface_match_receipts"
    __table_args__ = {"comment": "接口匹配浏览器写入的幂等回执，和工作流变更同提交"}

    requirement_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("requirements.requirement_id", ondelete="CASCADE"),
        primary_key=True,
        comment="发起写入的需求业务标识",
    )
    request_id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        comment="浏览器请求 UUID，在同需求内唯一",
    )
    signature: Mapped[str] = mapped_column(String(71), comment="绑定动作、请求载荷和发起人的摘要")
    response_json: Mapped[dict[str, Any]] = mapped_column(
        JSON,
        comment="成功写入返回的业务数据，用于同一请求原样重放",
    )
