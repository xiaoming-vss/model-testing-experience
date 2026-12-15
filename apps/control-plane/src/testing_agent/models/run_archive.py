"""Compressed terminal run detail, owned by the original row via a cascading FK."""

from sqlalchemy import ForeignKey, Integer, LargeBinary, String
from sqlalchemy.dialects.mysql import LONGBLOB
from sqlalchemy.orm import Mapped, mapped_column

from testing_agent.db.base import Base, CreatedAt


class Detail:
    payload: Mapped[bytes] = mapped_column(
        LargeBinary().with_variant(LONGBLOB(), "mysql"),
        comment="版本一运行详情 JSON 的 zlib 压缩字节",
    )
    sha256: Mapped[str] = mapped_column(String(64), comment="未压缩运行详情的 SHA-256 摘要")
    original_size: Mapped[int] = mapped_column(Integer, comment="原始运行详情的字节数")
    archived_at: Mapped[CreatedAt] = mapped_column(comment="详情归档时间（UTC）")


class ApiDetail(Detail, Base):
    __tablename__ = "api_case_runs_archive"
    __table_args__ = ({"comment": "终态运行历史详情，随对应运行记录删除"},)
    owner_id: Mapped[int] = mapped_column(
        ForeignKey("api_case_runs.id", name="fk_api_case_runs_archive_owner", ondelete="CASCADE"),
        primary_key=True,
        comment="所属运行记录内部主键",
    )


class UiDetail(Detail, Base):
    __tablename__ = "ui_test_case_runs_archive"
    __table_args__ = ({"comment": "终态运行历史详情，随对应运行记录删除"},)
    owner_id: Mapped[int] = mapped_column(
        ForeignKey(
            "ui_test_case_runs.id", name="fk_ui_test_case_runs_archive_owner", ondelete="CASCADE"
        ),
        primary_key=True,
        comment="所属运行记录内部主键",
    )


class SuiteDetail(Detail, Base):
    __tablename__ = "ui_test_suite_run_items_archive"
    __table_args__ = ({"comment": "终态运行历史详情，随对应运行记录删除"},)
    owner_id: Mapped[int] = mapped_column(
        ForeignKey(
            "ui_test_suite_run_items.id",
            name="fk_ui_test_suite_run_items_archive_owner",
            ondelete="CASCADE",
        ),
        primary_key=True,
        comment="所属运行记录内部主键",
    )


class PerfDetail(Detail, Base):
    __tablename__ = "perf_runs_archive"
    __table_args__ = ({"comment": "终态运行历史详情，随对应运行记录删除"},)
    owner_id: Mapped[int] = mapped_column(
        ForeignKey("perf_runs.id", name="fk_perf_runs_archive_owner", ondelete="CASCADE"),
        primary_key=True,
        comment="所属运行记录内部主键",
    )
