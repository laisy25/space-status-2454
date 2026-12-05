"""单元口径与分组汇总：整间出租取工位状态，工位区只报计数。"""

from __future__ import annotations

from datetime import timedelta

from space_status import StationStatus, UnitKind

from conftest import AT_DATE


def by_station_status(result, station):
    return next(s.status for s in result.stations if s.station_id == station.id)


def test_office_unit_takes_leased_status(site):
    unit = site.unit(kind=UnitKind.OFFICE, code="OF-101", floor="F2", product_type="premium")
    station = site.station(unit)
    site.leasing(unit)

    result = site.compute()

    assert result.unit_counts.leased == 1
    assert result.unit_counts.whole_unit_total == 1
    assert result.unit_counts.workstation_area_units == 0
    assert by_station_status(result, station) is StationStatus.LEASED


def test_suite_with_any_unavailable_station_is_unavailable(site):
    """整间出租不能只租一半：任一工位不可租，单元整体不可租。"""
    unit = site.unit(kind=UnitKind.SUITE, code="SU-201")
    rentable_station = site.station(unit)
    site.station(unit, rentable=False)
    site.leasing(unit)

    result = site.compute()

    assert by_station_status(result, rentable_station) is StationStatus.LEASED
    assert result.unit_counts.unavailable == 1
    assert result.unit_counts.leased == 0


def test_workstation_area_unit_has_no_single_status(site):
    unit = site.unit(kind=UnitKind.WORKSTATION_AREA, code="AREA-A")
    stations = [site.station(unit) for _ in range(4)]
    site.leasing(stations[0])
    site.reservation(station=stations[1])

    result = site.compute()

    assert result.unit_counts.workstation_area_units == 1
    assert result.unit_counts.whole_unit_total == 0
    assert result.unit_counts.reserved == 0  # 单元口径不统计工位区的预留
    assert result.counts.reserved == 1  # 工位口径统计


def test_reserved_office_unit_is_counted_as_reserved(site):
    unit = site.unit(kind=UnitKind.OFFICE)
    site.station(unit)
    site.reservation(unit=unit)

    assert site.compute().unit_counts.reserved == 1


def test_mixed_unit_is_reported_in_warnings(site):
    """同一间办公室里一半在租一半空置：数据可疑，但计数照实出。"""
    unit = site.unit(kind=UnitKind.OFFICE, code="OF-MIX")
    a = site.station(unit)
    site.station(unit)
    site.leasing(a)

    result = site.compute()

    assert any("OF-MIX" in w and "不一致" in w for w in result.warnings)
    assert result.unit_counts.leased == 1
    assert result.counts.vacant == 1


def test_station_groups_split_by_floor_and_product_type(site):
    f1_std = site.area(2, floor="F1", product_type="standard", code="AREA-F1S")
    f1_prem = site.area(2, floor="F1", product_type="premium", code="AREA-F1P")
    f2_std = site.area(2, floor="F2", product_type="standard", code="AREA-F2S")
    site.leasing(f1_std[0])
    site.leasing(f1_prem[1])

    result = site.compute()
    groups = {(g.floor, g.product_type): g for g in result.station_groups}

    assert set(groups) == {("F1", "standard"), ("F1", "premium"), ("F2", "standard")}
    assert groups[("F1", "standard")].counts.leased == 1
    assert groups[("F1", "premium")].counts.leased == 1
    assert groups[("F2", "standard")].counts.leased == 0
    assert groups[("F2", "standard")].occupancy.rate_pct == 0.0
    assert groups[("F1", "standard")].occupancy.rate_pct == 50.0


def test_station_groups_sum_back_to_site_totals(site):
    """分组是可加的：各分组分子/分母相加必须等于站点口径。"""
    site.area(3, floor="F1", product_type="standard")
    site.area(2, floor="F2", product_type="premium")
    site.leasing(site.stations[0])
    site.leasing(site.stations[3])

    result = site.compute()

    assert sum(g.counts.total_stations for g in result.station_groups) == result.counts.total_stations
    assert (
        sum(g.occupancy.numerator for g in result.station_groups)
        == result.occupancy.numerator
    )
    assert (
        sum(g.occupancy.denominator for g in result.station_groups)
        == result.occupancy.denominator
    )


def test_unit_groups_cover_whole_units_and_area_units_separately(site):
    office = site.unit(kind=UnitKind.OFFICE, floor="F5", product_type="premium")
    site.station(office)
    site.leasing(office)
    suite = site.unit(kind=UnitKind.SUITE, floor="F5", product_type="premium")
    site.station(suite)
    site.reservation(unit=suite)
    site.area(2, floor="F5", product_type="premium", code="AREA-F5P")

    result = site.compute()
    group = next(g for g in result.unit_groups if g.floor == "F5" and g.product_type == "premium")

    assert group.unit_total == 2
    assert group.workstation_area_units == 1
    assert group.leased == 1
    assert group.reserved == 1
    assert group.vacant == 0


def test_unit_expiring_flag_rolls_up_from_member_stations(site):
    unit = site.unit(kind=UnitKind.OFFICE, code="OF-EXP")
    site.station(unit)
    site.lease(AT_DATE - timedelta(days=100), AT_DATE + timedelta(days=30), unit=unit)

    assert site.compute().unit_counts.expiring_30d == 1


def test_unit_upcoming_flag_for_signed_future_lease(site):
    unit = site.unit(kind=UnitKind.SUITE, code="SU-UP")
    site.station(unit)
    site.lease(AT_DATE + timedelta(days=3), AT_DATE + timedelta(days=300), unit=unit)

    result = site.compute()

    assert result.unit_counts.upcoming == 1
    assert result.unit_counts.leased == 1


def test_unit_tags_do_not_leak_between_units(site):
    leased_unit = site.unit(kind=UnitKind.OFFICE, code="OF-L")
    site.station(leased_unit)
    site.leasing(leased_unit)
    vacant_unit = site.unit(kind=UnitKind.OFFICE, code="OF-V")
    site.station(vacant_unit)

    result = site.compute()

    assert result.unit_counts.leased == 1
    assert result.unit_counts.vacant == 1
    assert result.unit_counts.total_units == 2
