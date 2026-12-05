"""SQLAlchemy 2 模型。

遵循统一技术约定：业务表统一含 id(UUID)/org_id/site_id/created_at/created_by/
updated_at/deleted_at（软删除）；金额若有以「分」存整数（本单无金额字段）。
"""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    String,
    Uuid,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class CommonColumns:
    """统一审计列。deleted_at 非空即视为已删除，取数层统一过滤。"""

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False, index=True)
    site_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    created_by: Mapped[str] = mapped_column(String(64), nullable=False, default="system")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SpaceUnit(CommonColumns, Base):
    """单元：工位区（按工位出租）/ 独立办公室 / 套间（整间出租）。"""

    __tablename__ = "space_unit"

    code: Mapped[str] = mapped_column(String(32), nullable=False)
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    floor: Mapped[str] = mapped_column(String(16), nullable=False)
    product_type: Mapped[str] = mapped_column(String(32), nullable=False)
    rentable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    __table_args__ = (
        CheckConstraint("kind in ('workstation_area','office','suite')", name="ck_unit_kind"),
        Index("ix_space_unit_site_code", "site_id", "code", unique=True),
        Index("ix_space_unit_site_floor", "site_id", "floor", "product_type"),
    )


class SpaceStation(CommonColumns, Base):
    """工位。房态计算的最小粒度；floor/product_type 冗余存一份，便于分组不 JOIN。"""

    __tablename__ = "space_station"

    unit_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("space_unit.id", ondelete="CASCADE"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    floor: Mapped[str] = mapped_column(String(16), nullable=False)
    product_type: Mapped[str] = mapped_column(String(32), nullable=False)
    rentable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    __table_args__ = (
        Index("ix_space_station_site_code", "site_id", "code", unique=True),
        Index("ix_space_station_unit", "site_id", "unit_id"),
    )


class SpaceLease(CommonColumns, Base):
    """租约。station_id 与 unit_id 二选一；整间出租的单元挂 unit_id。"""

    __tablename__ = "space_lease"

    station_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("space_station.id", ondelete="CASCADE"), nullable=True
    )
    unit_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("space_unit.id", ondelete="CASCADE"), nullable=True
    )
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")

    __table_args__ = (
        CheckConstraint("end_date >= start_date", name="ck_lease_date_order"),
        CheckConstraint(
            "(station_id is not null) <> (unit_id is not null)", name="ck_lease_single_target"
        ),
        CheckConstraint(
            "status in ('active','terminated','expired')", name="ck_lease_status"
        ),
        # 热路径：按站点 + 工位取覆盖 at_date 的租约
        Index("ix_space_lease_station_range", "site_id", "station_id", "start_date", "end_date"),
        Index("ix_space_lease_unit_range", "site_id", "unit_id", "start_date", "end_date"),
    )


class SpaceReservation(CommonColumns, Base):
    """预留。expires_at 是时间点，与「当前时间」比较，不随 at_date 变化。"""

    __tablename__ = "space_reservation"

    station_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("space_station.id", ondelete="CASCADE"), nullable=True
    )
    unit_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("space_unit.id", ondelete="CASCADE"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        CheckConstraint(
            "status in ('active','cancelled','expired')", name="ck_reservation_status"
        ),
        CheckConstraint(
            "(station_id is not null) <> (unit_id is not null)",
            name="ck_reservation_single_target",
        ),
        Index("ix_space_reservation_station", "site_id", "station_id", "expires_at"),
        Index("ix_space_reservation_unit", "site_id", "unit_id", "expires_at"),
    )
