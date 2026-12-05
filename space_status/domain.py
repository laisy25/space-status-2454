"""领域对象：与 ORM 解耦的不可变输入，计算层只认这些结构。

计算层刻意不依赖 SQLAlchemy / FastAPI：单元测试可用内存快照直接驱动，
换存储（PostgreSQL、接口桩、其他服务 RPC）时算法一行不改。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from enum import Enum
from uuid import UUID


class UnitKind(str, Enum):
    """单元类型。独立办公室与套间整间出租，工位区按工位出租。"""

    WORKSTATION_AREA = "workstation_area"
    OFFICE = "office"
    SUITE = "suite"

    @property
    def is_whole_unit(self) -> bool:
        return self in (UnitKind.OFFICE, UnitKind.SUITE)


class StationStatus(str, Enum):
    LEASED = "leased"
    RESERVED = "reserved"
    VACANT = "vacant"
    UNAVAILABLE = "unavailable"


class LeaseStatus(str, Enum):
    ACTIVE = "active"
    TERMINATED = "terminated"
    EXPIRED = "expired"


class ReservationStatus(str, Enum):
    ACTIVE = "active"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


@dataclass(frozen=True, slots=True)
class Unit:
    id: UUID
    site_id: UUID
    code: str
    kind: UnitKind
    floor: str
    product_type: str
    rentable: bool = True

    @property
    def is_whole_unit(self) -> bool:
        return self.kind.is_whole_unit


@dataclass(frozen=True, slots=True)
class Station:
    id: UUID
    site_id: UUID
    unit_id: UUID
    code: str
    floor: str
    product_type: str
    rentable: bool = True


@dataclass(frozen=True, slots=True)
class Lease:
    """租约。station_id 与 unit_id 二选一：整间出租的单元挂 unit_id。"""

    id: UUID
    site_id: UUID
    start_date: date
    end_date: date
    status: LeaseStatus = LeaseStatus.ACTIVE
    station_id: UUID | None = None
    unit_id: UUID | None = None

    @property
    def target_key(self) -> tuple[str, UUID]:
        if self.station_id is not None:
            return ("station", self.station_id)
        if self.unit_id is not None:
            return ("unit", self.unit_id)
        raise ValueError(f"lease {self.id} 既无 station_id 也无 unit_id")


@dataclass(frozen=True, slots=True)
class Reservation:
    """预留。expires_at 是时间点（带时区），与「当前时间」比较，不与 at_date 比较。"""

    id: UUID
    site_id: UUID
    status: ReservationStatus
    expires_at: datetime
    station_id: UUID | None = None
    unit_id: UUID | None = None

    @property
    def target_key(self) -> tuple[str, UUID]:
        if self.station_id is not None:
            return ("station", self.station_id)
        if self.unit_id is not None:
            return ("unit", self.unit_id)
        raise ValueError(f"reservation {self.id} 既无 station_id 也无 unit_id")


@dataclass(frozen=True, slots=True)
class SpaceSnapshot:
    """一个站点的完整房态输入。一次装载，多次计算。"""

    units: tuple[Unit, ...]
    stations: tuple[Station, ...]
    leases: tuple[Lease, ...] = ()
    reservations: tuple[Reservation, ...] = ()
