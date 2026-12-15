from datetime import datetime

from sqlalchemy import JSON, DateTime, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from testing_agent.db.base import Base, CreatedAt, UpdatedAt


class PerfReport(Base):
    """Retain the index after run deletion until its private objects are removed."""

    __tablename__ = "perf_run_reports"
    __table_args__ = (
        Index("idx_perf_report_due", "status", "due_at"),
        {"comment": "手动性能运行的归档任务及私有时序分片索引"},
    )
    run_id: Mapped[str] = mapped_column(String(64), primary_key=True, comment="手动运行业务标识")
    status: Mapped[str] = mapped_column(
        String(20), default="pending", comment="归档状态：pending、building、ready、partial、failed"
    )
    generation: Mapped[int] = mapped_column(Integer, default=0, comment="认领代次及尝试次数")
    due_at: Mapped[datetime] = mapped_column(DateTime, comment="下次尝试或租约到期时间（UTC）")
    error_code: Mapped[str] = mapped_column(String(64), default="", comment="最近一次归档错误码")
    manifest: Mapped[list[dict]] = mapped_column(
        JSON, default=list, comment="分片时间范围、对象键及 SHA-256 清单"
    )
    created_at: Mapped[CreatedAt] = mapped_column(comment="登记时间（UTC）")
    updated_at: Mapped[UpdatedAt] = mapped_column(comment="更新时间（UTC）")
