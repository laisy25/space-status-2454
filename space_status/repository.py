"""取数层：把 ORM 行映射成领域快照，一次装载、多次计算。

房态接口每次请求只发 4 条 SELECT（单元/工位/租约/预留），全部命中
(site_id, ...) 复合索引；计算本身在内存里跑，不产生 N+1。
"""

from __future__ import annotations

from typing import Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from .domain import (
    Lease,
    LeaseStatus,
    Reservation,
    ReservationStatus,
    SpaceSnapshot,
    Station,
    Unit,
    UnitKind,
)
from .models import SpaceLease, SpaceReservation, SpaceStation, SpaceUnit


class SpaceStatusRepository(Protocol):
    """房态计算需要的最小取数接口。换数据源只需实现这一个方法。"""

    def load_snapshot(self, site_id: UUID) -> SpaceSnapshot: ...


class SqlAlchemyRepository:
    """PostgreSQL（或任何 SQLAlchemy 2 支持的库）取数实现。"""

    def __init__(self, session: Session) -> None:
        self._session = session

    def load_snapshot(self, site_id: UUID) -> SpaceSnapshot:
        session = self._session
        unit_rows = session.scalars(
            select(SpaceUnit).where(
                SpaceUnit.site_id == site_id, SpaceUnit.deleted_at.is_(None)
            )
        ).all()
        station_rows = session.scalars(
            select(SpaceStation).where(
                SpaceStation.site_id == site_id, SpaceStation.deleted_at.is_(None)
            )
        ).all()
        lease_rows = session.scalars(
            select(SpaceLease).where(
                SpaceLease.site_id == site_id, SpaceLease.deleted_at.is_(None)
            )
        ).all()
        reservation_rows = session.scalars(
            select(SpaceReservation).where(
                SpaceReservation.site_id == site_id, SpaceReservation.deleted_at.is_(None)
            )
        ).all()

        return SpaceSnapshot(
            units=tuple(
                Unit(
                    id=row.id,
                    site_id=row.site_id,
                    code=row.code,
                    kind=UnitKind(row.kind),
                    floor=row.floor,
                    product_type=row.product_type,
                    rentable=row.rentable,
                )
                for row in unit_rows
            ),
            stations=tuple(
                Station(
                    id=row.id,
                    site_id=row.site_id,
                    unit_id=row.unit_id,
                    code=row.code,
                    floor=row.floor,
                    product_type=row.product_type,
                    rentable=row.rentable,
                )
                for row in station_rows
            ),
            leases=tuple(
                Lease(
                    id=row.id,
                    site_id=row.site_id,
                    start_date=row.start_date,
                    end_date=row.end_date,
                    status=LeaseStatus(row.status),
                    station_id=row.station_id,
                    unit_id=row.unit_id,
                )
                for row in lease_rows
            ),
            reservations=tuple(
                Reservation(
                    id=row.id,
                    site_id=row.site_id,
                    status=ReservationStatus(row.status),
                    expires_at=row.expires_at,
                    station_id=row.station_id,
                    unit_id=row.unit_id,
                )
                for row in reservation_rows
            ),
        )


class SessionFactoryRepository:
    """按请求开一个 Session：HTTP 层不要跨请求持有会话。

    SQLAlchemy 的 Session 不是线程安全的，且长事务会让连接池被占满；
    这里每次 load_snapshot 用完立即关闭，把事务边界压在「一次取数」内。
    """

    def __init__(self, engine) -> None:  # noqa: ANN001 - Engine 类型在 sqlalchemy.engine
        self._engine = engine

    def load_snapshot(self, site_id: UUID) -> SpaceSnapshot:
        from sqlalchemy.orm import Session as _Session

        with _Session(self._engine) as session:
            return SqlAlchemyRepository(session).load_snapshot(site_id)


class InMemoryRepository:
    """测试与接口桩：直接拿一份快照应答，行为与 SQL 实现一致（同样按站点过滤）。"""

    def __init__(self, snapshot: SpaceSnapshot) -> None:
        self._snapshot = snapshot

    def load_snapshot(self, site_id: UUID) -> SpaceSnapshot:
        snapshot = self._snapshot
        return SpaceSnapshot(
            units=tuple(u for u in snapshot.units if u.site_id == site_id),
            stations=tuple(s for s in snapshot.stations if s.site_id == site_id),
            leases=tuple(l for l in snapshot.leases if l.site_id == site_id),
            reservations=tuple(r for r in snapshot.reservations if r.site_id == site_id),
        )
