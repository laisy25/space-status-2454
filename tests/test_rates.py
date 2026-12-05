"""出租率口径：occupancy = ①/可租，contracted = (①+②)/可租，预留只进分母不进分子。

对应验收 3。
"""

from __future__ import annotations

from datetime import timedelta

import pytest

from space_status import StationStatus

from conftest import AT_DATE


def _mix(site, leased=0, upcoming=0, reserved=0, vacant=0, unavailable=0):
    for _ in range(leased):
        site.leasing(site.area(1)[0])
    for _ in range(upcoming):
        station = site.area(1)[0]
        site.lease(
            AT_DATE + timedelta(days=7), AT_DATE + timedelta(days=200), station=station
        )
    for _ in range(reserved):
        site.reservation(station=site.area(1)[0])
    for _ in range(vacant):
        site.area(1)
    for _ in range(unavailable):
        unit = site.unit(rentable=False)
        site.station(unit)


def test_reservation_is_not_in_occupancy_numerator(site):
    """验收 3 前半：预留不进 occupancy 分子，但仍在可租分母里。"""
    _mix(site, leased=1, reserved=3, vacant=1)

    result = site.compute()

    assert result.occupancy.numerator == 1
    assert result.occupancy.denominator == 5
    assert result.occupancy.rate_pct == 20.0


def test_reservation_is_not_in_contracted_numerator(site):
    """验收 3 后半：预留也不进 contracted 分子。"""
    _mix(site, leased=1, reserved=3, vacant=1)

    result = site.compute()

    assert result.contracted.numerator == 1
    assert result.contracted.denominator == 5
    assert result.contracted.rate_pct == 20.0


def test_reserved_only_site_has_zero_rented(site):
    _mix(site, reserved=4)

    result = site.compute()

    assert result.counts.reserved == 4
    assert result.counts.leased == 0
    assert result.occupancy.numerator == 0
    assert result.contracted.numerator == 0
    assert result.occupancy.denominator == 4


def test_upcoming_counts_in_contracted_but_not_occupancy(site):
    _mix(site, leased=1, upcoming=1, vacant=1)

    result = site.compute()

    assert result.occupancy.numerator == 1
    assert result.contracted.numerator == 2
    assert result.occupancy.denominator == result.contracted.denominator == 3
    assert result.occupancy.rate_pct == 33.3
    assert result.contracted.rate_pct == 66.7


def test_unavailable_stations_are_out_of_denominator(site):
    _mix(site, leased=1, vacant=1, unavailable=3)

    result = site.compute()

    assert result.counts.unavailable == 3
    assert result.counts.rentable_total == 2
    assert result.occupancy.denominator == 2
    assert result.occupancy.rate_pct == 50.0


def test_all_unavailable_site_returns_null_rate(site):
    """没有可租房源时返回 null，而不是 0%（后者会被看板读成「全空」）。"""
    _mix(site, unavailable=2)

    result = site.compute()

    assert result.counts.rentable_total == 0
    assert result.occupancy.denominator == 0
    assert result.occupancy.rate_pct is None
    assert result.contracted.rate_pct is None


@pytest.mark.parametrize(
    ("leased", "total", "expected"),
    [
        (1, 3, 33.3),
        (2, 3, 66.7),
        (1, 8, 12.5),
        (7, 9, 77.8),
        (2, 2, 100.0),
        (0, 5, 0.0),
    ],
)
def test_rate_keeps_one_decimal(site, leased, total, expected):
    _mix(site, leased=leased, vacant=total - leased)

    result = site.compute()

    assert result.occupancy.denominator == total
    assert result.occupancy.rate_pct == expected


def test_rate_uses_half_up_not_bankers_rounding(site):
    """1/16 = 6.25%：业务口径四舍五入到 6.3，而非 banker's rounding 的 6.2。"""
    _mix(site, leased=1, vacant=15)

    result = site.compute()

    assert result.occupancy.rate_pct == 6.3


def test_counts_are_internally_consistent(site):
    _mix(site, leased=3, upcoming=2, reserved=4, vacant=5, unavailable=6)

    counts = site.compute().counts

    assert counts.leased == 5
    assert counts.leased_covering == 3
    assert counts.leased_upcoming == 2
    assert counts.leased + counts.reserved + counts.vacant + counts.unavailable == 20
    assert counts.total_stations == 20
    assert counts.rentable_total == counts.leased + counts.reserved + counts.vacant
    assert counts.rentable_total == counts.total_stations - counts.unavailable


def test_expiring_is_subset_of_covering(site):
    station = site.area(1)[0]
    site.lease(AT_DATE - timedelta(days=100), AT_DATE + timedelta(days=30), station=station)
    _mix(site, leased=1, vacant=1)

    counts = site.compute().counts

    assert counts.expiring_30d == 1
    assert counts.expiring_30d <= counts.leased_covering <= counts.leased


def test_numerator_never_exceeds_denominator(site):
    _mix(site, leased=2, upcoming=3, reserved=1, vacant=1)

    result = site.compute()

    assert result.occupancy.numerator <= result.occupancy.denominator
    assert result.contracted.numerator <= result.contracted.denominator
    assert result.contracted.numerator >= result.occupancy.numerator


def test_states_are_reported_per_station_not_per_unit(site):
    """工位区按工位算：同一单元里 3 个工位各进各的桶。"""
    unit = site.unit()
    stations = [site.station(unit) for _ in range(3)]
    site.leasing(stations[0])
    site.reservation(station=stations[1])

    result = site.compute()

    statuses = sorted(by_status for by_status in (s.status.value for s in result.stations))
    assert statuses == ["leased", "reserved", "vacant"]
    assert result.counts.total_stations == 3
    assert all(s.status is not StationStatus.UNAVAILABLE for s in result.stations)
