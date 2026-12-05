"""到期提醒：窗口 [at_date, at_date+30] 闭区间；已有续约则不再提醒。

对应验收 1 与验收 2。
"""

from __future__ import annotations

from datetime import timedelta

import pytest

from space_status import LeaseStatus, UnitKind

from conftest import AT_DATE, by_code


def _short_lease(site, station, days_to_end: int):
    return site.lease(
        AT_DATE - timedelta(days=200), AT_DATE + timedelta(days=days_to_end), station=station
    )


@pytest.mark.parametrize(
    ("days_to_end", "expected"),
    [
        (0, True),  # 今天到期：还在租，且必然到期
        (1, True),
        (29, True),
        (30, True),  # 验收 1：恰为 at_date + 30 天，要带
        (31, False),  # 验收 1：at_date + 31 天，不带
        (60, False),
    ],
)
def test_expiring_window_is_inclusive_of_day_30(site, days_to_end, expected):
    station = site.area(1)[0]
    _short_lease(site, station, days_to_end)

    state = by_code(site.compute(), station.code)

    assert state.status.value == "leased"
    assert state.expiring_30d is expected


def test_acceptance_exact_day_30_flagged(site):
    """验收 1 原文：end_date 恰为 at_date + 30 天时带 expiring_30d。"""
    unit = site.unit()
    station = site.station(unit)
    assert AT_DATE + timedelta(days=30) - AT_DATE == timedelta(days=30)
    _short_lease(site, station, 30)

    state = by_code(site.compute(), station.code)

    assert state.lease_end_date == AT_DATE + timedelta(days=30)
    assert state.expiring_30d is True


def test_acceptance_day_31_not_flagged(site):
    """验收 1 原文：+31 天时不带。"""
    station = site.area(1)[0]
    _short_lease(site, station, 31)

    state = by_code(site.compute(), station.code)

    assert state.lease_end_date == AT_DATE + timedelta(days=31)
    assert state.expiring_30d is False


def test_renewal_lease_exempts_expiring_flag(site):
    """验收 2：已有续约租约的工位不带 expiring_30d。"""
    station = site.area(1)[0]
    original = _short_lease(site, station, 12)
    site.lease(
        original.end_date + timedelta(days=1),
        original.end_date + timedelta(days=366),
        station=station,
    )

    state = by_code(site.compute(), station.code)

    assert state.status.value == "leased"
    assert state.expiring_30d is False


def test_renewal_at_unit_level_also_exempts(site):
    """整间办公室续约时租约挂单元，成员工位同样不该报警。"""
    unit = site.unit(kind=UnitKind.OFFICE)
    station = site.station(unit)
    original = site.lease(
        AT_DATE - timedelta(days=300), AT_DATE + timedelta(days=10), unit=unit
    )
    site.lease(
        original.end_date + timedelta(days=1),
        original.end_date + timedelta(days=400),
        unit=unit,
    )

    assert by_code(site.compute(), station.code).expiring_30d is False


def test_renewal_starting_on_end_date_does_not_exempt(site):
    """续约必须「在 end_date 之后」起租；同日递接算时间重叠，仍提示到期。"""
    station = site.area(1)[0]
    original = _short_lease(site, station, 10)
    site.lease(
        original.end_date,
        original.end_date + timedelta(days=365),
        station=station,
    )

    assert by_code(site.compute(), station.code).expiring_30d is True


def test_renewal_starting_before_end_date_does_not_exempt(site):
    station = site.area(1)[0]
    original = _short_lease(site, station, 10)
    site.lease(
        original.end_date - timedelta(days=5),
        original.end_date + timedelta(days=365),
        station=station,
    )

    assert by_code(site.compute(), station.code).expiring_30d is True


def test_cancelled_renewal_does_not_exempt(site):
    """续约被终止后，到期提醒必须回来。"""
    station = site.area(1)[0]
    original = _short_lease(site, station, 15)
    site.lease(
        original.end_date + timedelta(days=1),
        original.end_date + timedelta(days=365),
        station=station,
        status=LeaseStatus.TERMINATED,
    )

    assert by_code(site.compute(), station.code).expiring_30d is True


def test_upcoming_lease_never_flagged_expiring(site):
    """② 的租约还没起租，不存在「到期」概念。"""
    station = site.area(1)[0]
    site.lease(AT_DATE + timedelta(days=5), AT_DATE + timedelta(days=15), station=station)

    state = by_code(site.compute(), station.code)

    assert state.upcoming is True
    assert state.expiring_30d is False


def test_expiring_count_only_counts_leased_covering(site):
    expiring = site.area(1)[0]
    _short_lease(site, expiring, 30)
    long_lease = site.area(1)[0]
    _short_lease(site, long_lease, 200)
    reserved = site.area(1)[0]
    site.reservation(station=reserved)

    result = site.compute()

    assert result.counts.expiring_30d == 1
    assert result.counts.leased_covering == 2


def test_expiring_flag_repeats_across_neighbouring_days(site):
    """同一份租约，随着 at_date 推进，提醒窗口自然滑出。"""
    station = site.area(1)[0]
    end = AT_DATE + timedelta(days=40)
    site.lease(AT_DATE - timedelta(days=100), end, station=station)

    assert by_code(site.compute(AT_DATE), station.code).expiring_30d is False
    assert by_code(site.compute(AT_DATE + timedelta(days=9)), station.code).expiring_30d is False
    assert by_code(site.compute(AT_DATE + timedelta(days=10)), station.code).expiring_30d is True
    assert by_code(site.compute(AT_DATE + timedelta(days=40)), station.code).expiring_30d is True
    assert by_code(site.compute(AT_DATE + timedelta(days=41)), station.code).status.value == "vacant"
