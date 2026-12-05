"""测试夹具：一个显式的站点构建器，让每个用例的输入 3 行内读完。"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

import pytest

from space_status import (
    Lease,
    LeaseStatus,
    Reservation,
    ReservationStatus,
    SpaceSnapshot,
    Station,
    StationStatus,
    Unit,
    UnitKind,
)
from space_status.compute import compute_space_status

SITE = uuid.UUID("00000000-0000-0000-0000-0000000000aa")
OTHER_SITE = uuid.UUID("00000000-0000-0000-0000-0000000000bb")
ORG = uuid.UUID("00000000-0000-0000-0000-0000000000cc")

#: 判定基准日。用固定日期，避免用例随「今天」漂移。
AT_DATE = date(2026, 3, 1)
NOW = datetime(2026, 3, 1, 12, 0, 0, tzinfo=timezone.utc)


def _uid(*parts: object) -> uuid.UUID:
    return uuid.uuid5(uuid.NAMESPACE_URL, "https://example.invalid/test/" + "/".join(map(str, parts)))


@dataclass
class SiteBuilder:
    """按需拼装单元/工位/租约/预留，id 由序号派生，同构输入恒定。"""

    site_id: uuid.UUID = SITE
    units: list[Unit] = field(default_factory=list)
    stations: list[Station] = field(default_factory=list)
    leases: list[Lease] = field(default_factory=list)
    reservations: list[Reservation] = field(default_factory=list)
    _seq: int = 0

    def _next(self) -> int:
        self._seq += 1
        return self._seq

    # -------- 对象 -------- #
    def unit(
        self,
        code: str | None = None,
        kind: UnitKind = UnitKind.WORKSTATION_AREA,
        floor: str = "F3",
        product_type: str = "standard",
        rentable: bool = True,
    ) -> Unit:
        n = self._next()
        unit = Unit(
            id=_uid("unit", n),
            site_id=self.site_id,
            code=code or f"U-{n:03d}",
            kind=kind,
            floor=floor,
            product_type=product_type,
            rentable=rentable,
        )
        self.units.append(unit)
        return unit

    def station(
        self,
        unit: Unit,
        code: str | None = None,
        floor: str | None = None,
        product_type: str | None = None,
        rentable: bool = True,
    ) -> Station:
        n = self._next()
        station = Station(
            id=_uid("station", n),
            site_id=self.site_id,
            unit_id=unit.id,
            code=code or f"S-{n:03d}",
            floor=floor or unit.floor,
            product_type=product_type or unit.product_type,
            rentable=rentable,
        )
        self.stations.append(station)
        return station

    def area(self, count: int = 1, **kwargs) -> list[Station]:
        unit = self.unit(**kwargs)
        return [self.station(unit) for _ in range(count)]

    def lease(
        self,
        start: date,
        end: date,
        *,
        station: Station | None = None,
        unit: Unit | None = None,
        status: LeaseStatus = LeaseStatus.ACTIVE,
    ) -> Lease:
        if (station is None) == (unit is None):
            raise ValueError("租约必须且只能指向工位或单元之一")
        lease = Lease(
            id=_uid("lease", self._next()),
            site_id=self.site_id,
            start_date=start,
            end_date=end,
            status=status,
            station_id=station.id if station else None,
            unit_id=unit.id if unit else None,
        )
        self.leases.append(lease)
        return lease

    def leasing(self, target, *, days_to_end: int = 200, start_offset: int = -200, **kwargs):
        """便捷：以 AT_DATE 为基准写一份覆盖当天的租约。"""
        station, unit = (target, None) if isinstance(target, Station) else (None, target)
        return self.lease(
            AT_DATE + timedelta(days=start_offset),
            AT_DATE + timedelta(days=days_to_end),
            station=station,
            unit=unit,
            **kwargs,
        )

    def reservation(
        self,
        *,
        station: Station | None = None,
        unit: Unit | None = None,
        expires_in_hours: float = 24,
        expires_at: datetime | None = None,
        status: ReservationStatus = ReservationStatus.ACTIVE,
    ) -> Reservation:
        moment = expires_at if expires_at is not None else NOW + timedelta(hours=expires_in_hours)
        res = Reservation(
            id=_uid("res", self._next()),
            site_id=self.site_id,
            status=status,
            expires_at=moment,
            station_id=station.id if station else None,
            unit_id=unit.id if unit else None,
        )
        self.reservations.append(res)
        return res

    # -------- 计算 -------- #
    def snapshot(self) -> SpaceSnapshot:
        return SpaceSnapshot(
            units=tuple(self.units),
            stations=tuple(self.stations),
            leases=tuple(self.leases),
            reservations=tuple(self.reservations),
        )

    def compute(self, at_date: date = AT_DATE, *, include_stations: bool = True, now: datetime = NOW):
        return compute_space_status(
            self.site_id,
            at_date,
            self.snapshot(),
            now=now,
            include_stations=include_stations,
        )


@pytest.fixture
def site() -> SiteBuilder:
    return SiteBuilder()


@pytest.fixture
def at_date() -> date:
    return AT_DATE


@pytest.fixture
def now() -> datetime:
    return NOW


def by_code(result, code: str):
    """按工位编号取明细（明细顺序与编号无关，用例不该依赖顺序）。"""
    assert result.stations is not None, "用例需要 include_stations=True"
    for state in result.stations:
        if state.station_code == code:
            return state
    raise AssertionError(f"结果里没有工位 {code}：{[s.station_code for s in result.stations]}")


__all__ = [
    "AT_DATE",
    "NOW",
    "ORG",
    "OTHER_SITE",
    "SITE",
    "SiteBuilder",
    "StationStatus",
    "UnitKind",
    "by_code",
]
