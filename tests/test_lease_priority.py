"""状态优先级：leased ① > leased/upcoming ② > reserved ③ > vacant ④，不可租单独一档。"""

from __future__ import annotations

from datetime import timedelta

import pytest

from space_status import StationStatus, UnitKind

from conftest import AT_DATE, by_code


def test_covering_lease_makes_station_leased(site):
    station = site.area(1, code="AREA-01")[0]
    site.leasing(station)

    result = site.compute()

    assert by_code(result, station.code).status is StationStatus.LEASED
    assert result.occupancy.numerator == 1
    assert result.occupancy.denominator == 1


def test_lease_starting_on_at_date_still_covers(site):
    """起租日当天即算在租（闭区间左端）。"""
    station = site.area(1)[0]
    site.lease(AT_DATE, AT_DATE + timedelta(days=365), station=station)

    state = by_code(site.compute(), station.code)

    assert state.status is StationStatus.LEASED
    assert state.upcoming is False


def test_lease_ending_on_at_date_still_covers(site):
    """到期日当天仍算在租（闭区间右端），并把「30 天内」压到 0 天。"""
    station = site.area(1)[0]
    site.lease(AT_DATE - timedelta(days=365), AT_DATE, station=station)

    state = by_code(site.compute(), station.code)

    assert state.status is StationStatus.LEASED
    assert state.expiring_30d is True


def test_lease_starting_day_after_at_date_is_upcoming(site):
    station = site.area(1)[0]
    site.lease(AT_DATE + timedelta(days=1), AT_DATE + timedelta(days=200), station=station)

    state = by_code(site.compute(), station.code)

    assert state.status is StationStatus.LEASED
    assert state.upcoming is True
    # ② 进 contracted，不进 occupancy
    assert state.expiring_30d is False


def test_lease_ended_yesterday_does_not_cover(site):
    station = site.area(1)[0]
    site.lease(AT_DATE - timedelta(days=300), AT_DATE - timedelta(days=1), station=station)

    assert by_code(site.compute(), station.code).status is StationStatus.VACANT


def test_upcoming_lease_beats_reservation(site):
    """优先级 ② 高于 ③：已签待起租的工位不应显示成可被抢的预留。"""
    station = site.area(1)[0]
    site.lease(AT_DATE + timedelta(days=10), AT_DATE + timedelta(days=300), station=station)
    site.reservation(station=station)

    state = by_code(site.compute(), station.code)

    assert state.status is StationStatus.LEASED
    assert state.upcoming is True
    assert state.reservation_id is None


def test_reservation_applies_when_no_lease(site):
    station = site.area(1)[0]
    reservation = site.reservation(station=station)

    state = by_code(site.compute(), station.code)

    assert state.status is StationStatus.RESERVED
    assert state.reservation_id == reservation.id


def test_expired_reservation_is_ignored(site):
    station = site.area(1)[0]
    site.reservation(station=station, expires_in_hours=-1)

    assert by_code(site.compute(), station.code).status is StationStatus.VACANT


def test_reservation_expiring_exactly_now_is_not_reserved(site):
    """expires_at 必须严格晚于当前时间。"""
    station = site.area(1)[0]
    site.reservation(station=station, expires_in_hours=0)

    assert by_code(site.compute(), station.code).status is StationStatus.VACANT


def test_terminated_lease_is_ignored(site):
    from space_status import LeaseStatus

    station = site.area(1)[0]
    site.leasing(station, status=LeaseStatus.TERMINATED)

    assert by_code(site.compute(), station.code).status is StationStatus.VACANT


def test_deleted_or_other_status_lease_is_ignored(site):
    from space_status import LeaseStatus

    station = site.area(1)[0]
    site.leasing(station, status=LeaseStatus.EXPIRED)

    result = site.compute()
    assert by_code(result, station.code).status is StationStatus.VACANT
    assert result.occupancy.numerator == 0


def test_overlapping_leases_pick_latest_end_date(site):
    """时间重叠属脏数据，但不该让结果随机：取最晚到期的那份。"""
    station = site.area(1)[0]
    early = site.lease(AT_DATE - timedelta(days=10), AT_DATE + timedelta(days=5), station=station)
    late = site.lease(AT_DATE - timedelta(days=300), AT_DATE + timedelta(days=200), station=station)

    state = by_code(site.compute(), station.code)

    assert state.status is StationStatus.LEASED
    assert state.lease_id == late.id
    assert state.lease_id != early.id
    assert state.expiring_30d is False


def test_unit_level_lease_covers_every_member_station(site):
    """独立办公室整间出租：租约挂单元，成员工位全部在租。"""
    unit = site.unit(kind=UnitKind.OFFICE, code="OF-01")
    stations = [site.station(unit) for _ in range(3)]
    site.leasing(unit)

    result = site.compute()

    for station in stations:
        assert by_code(result, station.code).status is StationStatus.LEASED
    assert result.counts.leased_covering == 3


def test_not_rentable_station_is_unavailable(site):
    station = site.area(1)[0]
    blocked = site.station(site.units[0], rentable=False)
    site.leasing(station)

    result = site.compute()

    assert by_code(result, station.code).status is StationStatus.LEASED
    assert by_code(result, blocked.code).status is StationStatus.UNAVAILABLE
    assert result.counts.unavailable == 1
    # 不可租工位不进分母
    assert result.occupancy.denominator == 1


def test_not_rentable_unit_makes_members_unavailable(site):
    unit = site.unit(rentable=False, code="AREA-BAD")
    stations = [site.station(unit) for _ in range(2)]
    good = site.area(1, code="AREA-GOOD")[0]
    site.leasing(good)

    result = site.compute()

    for station in stations:
        state = by_code(result, station.code)
        assert state.status is StationStatus.UNAVAILABLE
        assert state.unavailable_reason == "not_rentable_unit"
    assert result.occupancy.denominator == 1


def test_unavailable_station_ignores_its_lease(site):
    """不可租优先于租约：先关房，再谈租约。"""
    unit = site.unit(rentable=False)
    station = site.station(unit)
    site.leasing(station)

    result = site.compute()

    assert by_code(result, station.code).status is StationStatus.UNAVAILABLE
    assert result.counts.leased == 0


def test_station_without_any_lease_is_vacant(site):
    station = site.area(1)[0]

    result = site.compute()

    assert by_code(result, station.code).status is StationStatus.VACANT
    assert result.occupancy.numerator == 0
    assert result.occupancy.denominator == 1
    assert result.occupancy.rate_pct == 0.0


def test_multiple_stations_get_independent_states(site):
    unit = site.unit()
    a, b, c, d = [site.station(unit) for _ in range(4)]
    site.leasing(a)
    site.lease(AT_DATE + timedelta(days=5), AT_DATE + timedelta(days=100), station=b)
    site.reservation(station=c)

    result = site.compute()

    assert by_code(result, a.code).status is StationStatus.LEASED
    assert by_code(result, b.code).upcoming is True
    assert by_code(result, c.code).status is StationStatus.RESERVED
    assert by_code(result, d.code).status is StationStatus.VACANT


@pytest.mark.parametrize(
    ("covering", "upcoming", "reserved", "expected_status", "expected_upcoming"),
    [
        (True, True, True, StationStatus.LEASED, False),   # ① 压过 ②：当天已租，不再标待起租
        (True, False, True, StationStatus.LEASED, False),  # ① 压过 ③
        (False, True, True, StationStatus.LEASED, True),   # ② 压过 ③
        (False, False, True, StationStatus.RESERVED, False),  # ③ 压过 ④
        (False, False, False, StationStatus.VACANT, False),   # ④ 兜底
    ],
)
def test_priority_ladder_is_locked(site, covering, upcoming, reserved, expected_status, expected_upcoming):
    """四态优先级逐级锁定：任意组合下只有最高优先级生效。"""
    station = site.area(1)[0]
    if covering:
        site.leasing(station)
    if upcoming:
        site.lease(AT_DATE + timedelta(days=3), AT_DATE + timedelta(days=180), station=station)
    if reserved:
        site.reservation(station=station)

    result = site.compute()
    state = by_code(result, station.code)

    assert state.status is expected_status
    assert state.upcoming is expected_upcoming
    # 每个工位只进一个桶
    assert (
        result.counts.leased + result.counts.reserved + result.counts.vacant
        == result.counts.rentable_total
        == 1
    )


def test_reserved_and_upcoming_on_same_station_only_upcoming_counts(site):
    """reserved 与 upcoming 同时命中：预留不计数，也不进任何比率分子。"""
    station = site.area(1)[0]
    site.lease(AT_DATE + timedelta(days=2), AT_DATE + timedelta(days=200), station=station)
    site.reservation(station=station)

    result = site.compute()

    assert result.counts.reserved == 0
    assert result.counts.leased_upcoming == 1
    assert result.occupancy.numerator == 0
    assert result.contracted.numerator == 1
    assert result.occupancy.denominator == result.contracted.denominator == 1

