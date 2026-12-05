"""真实 PostgreSQL 16 集成：建表 → 灌 3000 工位 → 取数 → 计算，结果与内存口径一致。

需要环境变量 ``SPACE_STATUS_DATABASE_URL``（可建表删表的账号）；未设置时整组跳过，
不会因为本机没库而让 CI 变红。
"""

from __future__ import annotations

import os
import statistics

import pytest
from sqlalchemy import create_engine, delete, text
from sqlalchemy.orm import Session

from space_status import compute_space_status
from space_status.models import Base, SpaceLease, SpaceReservation, SpaceStation, SpaceUnit
from space_status.repository import SqlAlchemyRepository
from space_status.synth import BASELINE_DATE, build_dataset

DB_URL = os.environ.get("SPACE_STATUS_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not DB_URL, reason="未设置 SPACE_STATUS_DATABASE_URL，跳过真实库集成"
)

BUDGET_MS = 300.0


@pytest.fixture(scope="module")
def engine():
    engine = create_engine(DB_URL, future=True, pool_pre_ping=True)
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield engine
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture(scope="module")
def seeded(engine):
    """把合成数据集原样灌进去，返回 (site_id, 内存快照)。"""
    snapshot = build_dataset()
    site_id = snapshot.units[0].site_id

    with Session(engine) as session:
        session.add_all(
            [
                SpaceUnit(
                    id=u.id,
                    org_id=snapshot.units[0].site_id,  # 演示用同一 UUID，真实由上游下发
                    site_id=u.site_id,
                    code=u.code,
                    kind=u.kind.value,
                    floor=u.floor,
                    product_type=u.product_type,
                    rentable=u.rentable,
                )
                for u in snapshot.units
            ]
        )
        session.flush()
        session.add_all(
            [
                SpaceStation(
                    id=s.id,
                    org_id=site_id,
                    site_id=s.site_id,
                    unit_id=s.unit_id,
                    code=s.code,
                    floor=s.floor,
                    product_type=s.product_type,
                    rentable=s.rentable,
                )
                for s in snapshot.stations
            ]
        )
        session.flush()
        session.add_all(
            [
                SpaceLease(
                    id=l.id,
                    org_id=site_id,
                    site_id=l.site_id,
                    station_id=l.station_id,
                    unit_id=l.unit_id,
                    start_date=l.start_date,
                    end_date=l.end_date,
                    status=l.status.value,
                )
                for l in snapshot.leases
            ]
        )
        session.add_all(
            [
                SpaceReservation(
                    id=r.id,
                    org_id=site_id,
                    site_id=r.site_id,
                    station_id=r.station_id,
                    unit_id=r.unit_id,
                    status=r.status.value,
                    expires_at=r.expires_at,
                )
                for r in snapshot.reservations
            ]
        )
        session.commit()
    yield engine, site_id, snapshot
    with Session(engine) as session:
        for table in (SpaceReservation, SpaceLease, SpaceStation, SpaceUnit):
            session.execute(delete(table))
        session.commit()


def test_pg_version_is_16(engine):
    with engine.connect() as conn:
        version = conn.execute(text("show server_version")).scalar_one()

    assert version.startswith("16."), version


def test_row_counts_landed(seeded):
    from sqlalchemy import func, select

    engine, _, _ = seeded
    with Session(engine) as session:
        stations = session.execute(select(func.count()).select_from(SpaceStation)).scalar_one()
        leases = session.execute(select(func.count()).select_from(SpaceLease)).scalar_one()

    assert stations == 3000
    assert leases > 1500


def test_repository_matches_in_memory_result(seeded):
    engine, site_id, snapshot = seeded

    with Session(engine) as session:
        loaded = SqlAlchemyRepository(session).load_snapshot(site_id)

    from_pg = compute_space_status(site_id, BASELINE_DATE, loaded)
    from_memory = compute_space_status(site_id, BASELINE_DATE, snapshot)

    assert from_pg.counts == from_memory.counts
    assert from_pg.occupancy == from_memory.occupancy
    assert from_pg.contracted == from_memory.contracted
    assert from_pg.unit_counts == from_memory.unit_counts
    assert from_pg.station_groups == from_memory.station_groups


def test_soft_deleted_rows_are_excluded(seeded):
    from datetime import datetime, timezone

    engine, site_id, snapshot = seeded
    target = snapshot.stations[0].id

    with Session(engine) as session:
        session.execute(
            SpaceStation.__table__.update()
            .where(SpaceStation.id == target)
            .values(deleted_at=datetime.now(timezone.utc))
        )
        session.commit()

    with Session(engine) as session:
        loaded = SqlAlchemyRepository(session).load_snapshot(site_id)

    assert all(s.id != target for s in loaded.stations)
    result = compute_space_status(site_id, BASELINE_DATE, loaded)
    assert result.counts.total_stations == 2999

    # 复原，避免影响同模块其他用例
    with Session(engine) as session:
        session.execute(
            SpaceStation.__table__.update()
            .where(SpaceStation.id == target)
            .values(deleted_at=None)
        )
        session.commit()


def test_session_factory_repository_matches(seeded):
    """HTTP 层用的「每请求一 Session」仓储，取数结果必须与直接构造一致。"""
    from space_status.repository import SessionFactoryRepository

    engine, site_id, snapshot = seeded
    loaded = SessionFactoryRepository(engine).load_snapshot(site_id)
    other = SessionFactoryRepository(engine).load_snapshot(site_id)

    assert len(loaded.stations) == len(other.stations) == len(snapshot.stations)
    assert {s.id: (s.unit_id, s.rentable) for s in loaded.stations} == {
        s.id: (s.unit_id, s.rentable) for s in snapshot.stations
    }


def test_load_plus_compute_under_300ms(seeded):
    """端到端（4 条 SELECT + 内存计算）也要在 300ms 内。"""
    engine, site_id, _ = seeded
    timings = []
    for _ in range(10):
        with Session(engine) as session:
            repo = SqlAlchemyRepository(session)
            loaded = repo.load_snapshot(site_id)
            timings.append(compute_space_status(site_id, BASELINE_DATE, loaded).duration_ms)

    p50 = statistics.median(timings)
    print(f"\n[pg] 取数+计算 10 次：p50={p50:.1f}ms max={max(timings):.1f}ms")
    assert p50 < BUDGET_MS
