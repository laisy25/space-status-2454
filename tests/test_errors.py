"""输入校验与站点隔离：脏数据明确报错，别的站点数据不能串进来。"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone

import pytest

from space_status import (
    InvalidDateError,
    InvalidLeaseError,
    SpaceSnapshot,
    Station,
    StationStatus,
    Unit,
    UnitKind,
    UnknownUnitError,
    compute_space_status,
)
from space_status.compute import compute_space_status as compute

from conftest import AT_DATE, NOW, ORG, OTHER_SITE, SITE


def test_unknown_unit_is_rejected(site):
    """工位指向不存在的单元：报错，不静默算成空置。"""
    ghost = Station(
        id=uuid.uuid4(),
        site_id=SITE,
        unit_id=uuid.uuid4(),
        code="S-GHOST",
        floor="F1",
        product_type="standard",
        rentable=True,
    )
    snapshot = SpaceSnapshot(units=(), stations=(ghost,), leases=(), reservations=())

    with pytest.raises(UnknownUnitError):
        compute(SITE, AT_DATE, snapshot)


def test_datetime_at_date_is_rejected(site):
    site.area(1)
    with pytest.raises(InvalidDateError):
        compute(SITE, datetime(2026, 3, 1, 9, 30), site.snapshot())


def test_none_at_date_is_rejected(site):
    site.area(1)
    with pytest.raises(InvalidDateError):
        compute(SITE, None, site.snapshot())


def test_string_at_date_is_rejected(site):
    site.area(1)
    with pytest.raises(InvalidDateError):
        compute(SITE, "2026-03-01", site.snapshot())


def test_reversed_lease_dates_are_rejected(site):
    station = site.area(1)[0]
    site.lease(AT_DATE + timedelta(days=10), AT_DATE - timedelta(days=10), station=station)

    with pytest.raises(InvalidLeaseError):
        site.compute()


def test_lease_without_target_is_rejected():
    from space_status import Lease, LeaseStatus

    with pytest.raises(ValueError, match="station_id"):
        Lease(
            id=uuid.uuid4(),
            site_id=SITE,
            start_date=AT_DATE,
            end_date=AT_DATE + timedelta(days=1),
            status=LeaseStatus.ACTIVE,
        ).target_key


def test_other_site_rows_do_not_leak(site):
    """快照里混入别的站点，只算本站点。"""
    mine = site.area(1)[0]
    site.leasing(mine)

    other_unit = Unit(
        id=uuid.uuid4(),
        site_id=OTHER_SITE,
        code="OTHER-1",
        kind=UnitKind.WORKSTATION_AREA,
        floor="F9",
        product_type="standard",
    )
    other_station = Station(
        id=uuid.uuid4(),
        site_id=OTHER_SITE,
        unit_id=other_unit.id,
        code="OTHER-S1",
        floor="F9",
        product_type="standard",
    )
    snapshot = site.snapshot()
    mixed = SpaceSnapshot(
        units=snapshot.units + (other_unit,),
        stations=snapshot.stations + (other_station,),
        leases=snapshot.leases,
        reservations=snapshot.reservations,
    )

    result = compute(SITE, AT_DATE, mixed)

    assert result.counts.total_stations == 1
    assert result.counts.leased == 1


def test_other_site_lease_does_not_cover_my_station(site):
    station = site.area(1)[0]
    from space_status import Lease, LeaseStatus

    foreign = Lease(
        id=uuid.uuid4(),
        site_id=OTHER_SITE,
        start_date=AT_DATE - timedelta(days=10),
        end_date=AT_DATE + timedelta(days=100),
        status=LeaseStatus.ACTIVE,
        station_id=station.id,
    )
    snapshot = site.snapshot()

    result = compute(
        SITE, AT_DATE, SpaceSnapshot(snapshot.units, snapshot.stations, (foreign,), ())
    )

    assert result.counts.leased == 0
    assert result.counts.vacant == 1


def test_empty_site_returns_zero_counts(site):
    result = site.compute()

    assert result.counts.total_stations == 0
    assert result.counts.rentable_total == 0
    assert result.occupancy.rate_pct is None
    assert result.station_groups == []
    assert result.unit_groups == []


def test_result_is_json_serialisable(site):
    site.leasing(site.area(1)[0])
    result = site.compute()

    payload = result.model_dump(mode="json")

    assert payload["site_id"] == str(SITE)
    assert payload["at_date"] == "2026-03-01"
    assert payload["counts"]["leased"] == 1
    assert isinstance(payload["occupancy"]["rate_pct"], float)


def test_naive_reservation_timestamp_is_treated_as_utc(site):
    """历史数据里可能有 naive 时间戳，按 UTC 解释而不是崩掉。"""
    from space_status import Reservation, ReservationStatus

    station = site.area(1)[0]
    naive = Reservation(
        id=uuid.uuid4(),
        site_id=SITE,
        status=ReservationStatus.ACTIVE,
        expires_at=datetime(2026, 3, 2, 0, 0, 0),
        station_id=station.id,
    )
    snapshot = site.snapshot()

    result = compute(
        SITE,
        AT_DATE,
        SpaceSnapshot(snapshot.units, snapshot.stations, (), (naive,)),
        now=NOW,
    )

    assert result.counts.reserved == 1


def test_at_date_change_does_not_need_reload(site):
    """同一份快照可在不同 at_date 上反复计算（看板按日回看）。"""
    station = site.area(1)[0]
    site.lease(AT_DATE + timedelta(days=5), AT_DATE + timedelta(days=100), station=station)
    snapshot = site.snapshot()

    today = compute(SITE, AT_DATE, snapshot, now=NOW)
    later = compute(SITE, AT_DATE + timedelta(days=10), snapshot, now=NOW)

    assert today.counts.leased_upcoming == 1
    assert today.counts.leased_covering == 0
    assert later.counts.leased_upcoming == 0
    assert later.counts.leased_covering == 1


def test_now_only_affects_reservations(site):
    station = site.area(1)[0]
    site.reservation(station=station, expires_in_hours=10)
    snapshot = site.snapshot()

    fresh = compute(SITE, AT_DATE, snapshot, now=NOW)
    stale = compute(SITE, AT_DATE, snapshot, now=NOW + timedelta(hours=11))

    assert fresh.counts.reserved == 1
    assert stale.counts.reserved == 0
    assert stale.counts.vacant == 1


def test_deterministic_across_runs(site):
    """同样的输入必须给同样的顺序与同样的数字（看板要能对比）。"""
    site.area(5, code="AREA-X")
    site.leasing(site.stations[2])

    first = site.compute().model_dump(mode="json")
    second = site.compute().model_dump(mode="json")
    first.pop("duration_ms")
    first.pop("computed_at")
    second.pop("duration_ms")
    second.pop("computed_at")

    assert first == second
