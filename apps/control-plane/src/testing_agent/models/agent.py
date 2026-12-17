from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from testing_agent.db.base import Base, CreatedAt, IdPk


class AgentDevice(Base):
    __tablename__ = "agent_device_requests"
    __table_args__ = {"comment": "一次性设备授权申请，短码与设备秘密仅保存摘要"}
    id: Mapped[IdPk] = mapped_column(comment="内部主键")
    request_id: Mapped[str] = mapped_column(String(64), unique=True, comment="设备申请编号")
    device_hash: Mapped[str] = mapped_column(String(64), unique=True, comment="设备秘密摘要")
    code_hash: Mapped[str] = mapped_column(String(64), unique=True, comment="短码密钥摘要")
    client: Mapped[str] = mapped_column(String(80), comment="客户端自报名称")
    operations: Mapped[list[str]] = mapped_column(JSON, comment="请求操作")
    state: Mapped[str] = mapped_column(
        String(16), comment="设备授权状态：pending/approved/denied/consumed"
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), index=True, comment="设备申请过期时间 UTC"
    )
    next_poll: Mapped[datetime] = mapped_column(DateTime(timezone=True), comment="最早轮询时间 UTC")
    approver: Mapped[str | None] = mapped_column(String(64), comment="批准用户编号")
    version: Mapped[int | None] = mapped_column(comment="批准时令牌版本")
    pairs: Mapped[list[dict] | None] = mapped_column(JSON, comment="批准项目操作对")
    grant_expiry: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), comment="批准有效期 UTC"
    )


class AgentGrant(Base):
    __tablename__ = "agent_grants"
    __table_args__ = (
        Index("ix_agent_owner_time", "user_id", "created_at"),
        {"comment": "用户签发的受限 Agent 授权"},
    )
    id: Mapped[IdPk] = mapped_column(comment="内部主键")
    grant_id: Mapped[str] = mapped_column(String(64), unique=True, comment="授权业务编号")
    user_id: Mapped[str] = mapped_column(String(64), comment="授权用户编号")
    name: Mapped[str] = mapped_column(String(80), comment="设备或令牌名称")
    kind: Mapped[str] = mapped_column(String(16), comment="授权方式：device 或 pat")
    digest: Mapped[str] = mapped_column(String(64), unique=True, comment="随机凭据摘要")
    version: Mapped[int] = mapped_column(comment="签发时账号版本")
    created_at: Mapped[CreatedAt] = mapped_column(comment="签发时间 UTC")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), comment="到期时间 UTC")
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), comment="撤销时间 UTC"
    )
    last_used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), comment="最后访问时间 UTC"
    )


class AgentAction(Base):
    __tablename__ = "agent_grant_actions"
    __table_args__ = (
        UniqueConstraint("grant_id", "project_id", "operation"),
        {"comment": "项目与操作必须成对匹配"},
    )
    id: Mapped[IdPk] = mapped_column(comment="内部主键")
    grant_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("agent_grants.grant_id", ondelete="CASCADE"), comment="授权编号"
    )
    project_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        index=True,
        comment="项目编号",
    )
    operation: Mapped[str] = mapped_column(String(32), comment="允许操作")


class AgentAudit(Base):
    __tablename__ = "agent_audit_events"
    __table_args__ = (
        Index("ix_agent_audit_owner", "user_id", "created_at"),
        {"comment": "脱敏 Agent 操作记录，独立保留 90 天"},
    )
    id: Mapped[IdPk] = mapped_column(comment="内部主键")
    event_id: Mapped[str] = mapped_column(String(64), unique=True, comment="事件追踪编号")
    user_id: Mapped[str] = mapped_column(String(64), comment="账号编号")
    grant_id: Mapped[str | None] = mapped_column(String(64), comment="授权编号")
    operation: Mapped[str] = mapped_column(String(48), comment="操作名")
    outcome: Mapped[int] = mapped_column(comment="业务结果码")
    created_at: Mapped[CreatedAt] = mapped_column(index=True, comment="发生时间 UTC")


class AgentGenerationRun(Base):
    __tablename__ = "agent_generation_runs"
    __table_args__ = {"comment": "通过 Agent 派发的生成尝试与原始授权绑定"}
    attempt_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("ai_generation_attempts.id", ondelete="CASCADE"),
        primary_key=True,
        comment="平台生成尝试编号",
    )
    grant_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("agent_grants.grant_id", ondelete="CASCADE"),
        index=True,
        comment="发起本次生成的唯一授权编号",
    )


class AgentCandidateCheck(Base):
    __tablename__ = "agent_candidate_checks"
    __table_args__ = {"comment": "功能候选快照的外部自检及澄清记录"}
    snapshot_id: Mapped[str] = mapped_column(
        String(64), primary_key=True, comment="自检绑定的候选快照编号"
    )
    candidate_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("ai_generation_candidates.candidate_id", ondelete="CASCADE"),
        comment="被检查候选编号",
    )
    report: Mapped[dict] = mapped_column(JSON, comment="自检结论、问题、定位及提交身份")
    answers: Mapped[list] = mapped_column(JSON, comment="按问题追加的回答、来源和提交身份")
    child_id: Mapped[str | None] = mapped_column(String(64), comment="本次自检已生成的修订候选编号")


class AgentCreationReceipt(Base):
    __tablename__ = "agent_creation_receipts"
    __table_args__ = {"comment": "Agent 迭代与需求创建回执，随授权清理"}
    grant_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("agent_grants.grant_id", ondelete="CASCADE"),
        primary_key=True,
        comment="原始授权编号",
    )
    request_id: Mapped[str] = mapped_column(
        String(36), primary_key=True, comment="调用方创建请求 UUID"
    )
    binding: Mapped[str] = mapped_column(String(64), comment="操作、父资源及输入的绑定摘要")
    resource_id: Mapped[str] = mapped_column(String(64), comment="首次创建的迭代或需求业务编号")
