"""Operator-managed scheduling controls. Registration never grants business access."""

from datetime import datetime

from sqlalchemy import JSON, Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from testing_agent.db.base import Base


class WorkerNode(Base):
    __tablename__ = "worker_nodes"
    __table_args__ = (
        Index("ix_worker_nodes_seen", "last_seen_at"),
        {"comment": "按任务域登记的执行节点及管理员维护的派发规则"},
    )
    domain: Mapped[str] = mapped_column(String(16), primary_key=True, comment="节点可领取的任务域")
    worker_id: Mapped[str] = mapped_column(
        String(128), primary_key=True, comment="领取协议中的节点标识"
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), comment="最近一次领取轮询时间（UTC）"
    )
    capabilities: Mapped[list[str]] = mapped_column(
        JSON, default=list, comment="最近声明的能力名称列表 JSON"
    )
    labels: Mapped[list[str]] = mapped_column(
        JSON, default=list, comment="管理员分配的节点标签列表 JSON"
    )
    draining: Mapped[bool] = mapped_column(
        Boolean, default=False, comment="是否暂停领取新任务，已有领取不受影响"
    )


class ProjectDispatch(Base):
    __tablename__ = "project_dispatch"
    __table_args__ = (
        CheckConstraint("max_active BETWEEN 0 AND 10000", name="active_range"),
        {"comment": "项目各任务域的并发上限与节点选择条件"},
    )
    project_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("projects.project_id", name="fk_dispatch_project", ondelete="CASCADE"),
        primary_key=True,
        comment="项目业务标识",
    )
    domain: Mapped[str] = mapped_column(String(16), primary_key=True, comment="受限的任务域")
    required_label: Mapped[str] = mapped_column(
        String(64), default="", comment="要求的节点标签，空串不限制"
    )
    max_active: Mapped[int] = mapped_column(
        Integer, default=0, comment="同时执行的任务数上限，零表示不限制"
    )
