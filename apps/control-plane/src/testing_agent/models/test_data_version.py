from sqlalchemy import ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from testing_agent.db.base import Base, IdPk


class TestDataVersion(Base):
    __tablename__ = "test_data_versions"
    __table_args__ = (
        UniqueConstraint("asset_id", "number"),
        {"comment": "项目测试数据资产与已发布的不可变文件版本"},
    )
    id: Mapped[IdPk] = mapped_column(comment="数据库内部主键")
    asset_id: Mapped[str] = mapped_column(String(64), comment="测试数据资产业务标识")
    number: Mapped[int] = mapped_column(Integer, comment="同资产内从一开始递增的版本号")
    file_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("stored_files.file_id"),
        unique=True,
        comment="已核验的统一文件业务标识及不可变版本标识",
    )
