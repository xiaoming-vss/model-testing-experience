from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from testing_agent.core.tracing import traceparent as current_traceparent
from testing_agent.db.base import Base, CreatedAt, IdPk


class WorkerTask(Base):
    __tablename__ = "worker_tasks"
    __table_args__ = (
        UniqueConstraint("domain", "task_id", name="uk_worker_domain_task"),
        UniqueConstraint("domain", "worker_id", "claim_request_id", name="uk_worker_claim_request"),
        Index("idx_worker_domain_status_created", "domain", "status", "created_at"),
        Index("idx_worker_status_created_domain", "status", "created_at", "id", "domain"),
        Index("idx_worker_project_active", "domain", "project_id", "status"),
        Index("idx_worker_domain_lease", "domain", "status", "lease_expires_at", "id"),
        {"comment": "AI/API/UI/PERF Worker 执行队列及领取租约；集成任务使用独立队列"},
    )
    id: Mapped[IdPk] = mapped_column(comment="数据库内部主键")
    project_id: Mapped[str | None] = mapped_column(
        String(64), comment="派发项目业务标识，旧队列未记录时为空"
    )
    domain: Mapped[str] = mapped_column(
        String(10), nullable=False, comment="Worker 任务域，用于区分 AI/API/UI/PERF 队列"
    )
    traceparent: Mapped[str | None] = mapped_column(
        String(55), default=current_traceparent, comment="入队请求的 W3C 追踪上下文，未采集时为空"
    )
    task_id: Mapped[str] = mapped_column(
        String(64), nullable=False, comment="所属任务业务标识；与任务域组成唯一键"
    )
    task_type: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        comment=(
            "Worker 执行任务类型：AI 域 requirement_analysis/functional_case_gene"
            "rate/api_case_generate/ui_case_generate/perf_case_generate/"
            "repository_profile/api_interface_match/t"
            "est_report_generate/code_risk_analysis/test_order_graph/test"
            "_order_case_visualization；API 域 api_collection_run/api_case_"
            "debug；UI 域 suite_run/case_debug；性能域 perf_run"
        ),
    )
    required_capability: Mapped[str | None] = mapped_column(
        String(64), comment="AI 或性能任务需要的 Worker 协议能力；空值可由旧 Worker 领取"
    )
    run_id: Mapped[str] = mapped_column(
        String(64), index=True, nullable=False, comment="运行业务标识"
    )
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="pending",
        comment=(
            "AI Worker 任务状态：pending/queued/claimed/running/success/failed"
            "/error/canceled/skipped"
        ),
    )
    worker_id: Mapped[str] = mapped_column(
        String(120), nullable=False, default="", comment="领取或执行任务的 Worker 标识"
    )
    claim_request_id: Mapped[str | None] = mapped_column(
        String(36), comment="性能 Worker 领取请求 UUID，用于在原租约内重放"
    )
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), index=True, nullable=True, comment="当前执行租约到期时间（UTC）"
    )
    heartbeat_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, comment="当前领取的最近心跳时间（UTC）"
    )
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, comment="执行开始时间（UTC）"
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, comment="执行结束时间（UTC）"
    )
    error_message: Mapped[str] = mapped_column(
        Text, nullable=False, default="", comment="执行或同步错误信息"
    )
    created_at: Mapped[CreatedAt] = mapped_column(comment="记录创建时间（UTC）")
