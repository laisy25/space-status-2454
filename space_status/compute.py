"""房态计算服务：compute_space_status(site_id, at_date)。

判定顺序（严格按任务书优先级）：
    ① leased   覆盖 at_date 的活动租约        → 可附 expiring_30d
    ② leased + upcoming=true                 → 已签待起租（start_date 晚于 at_date）
    ③ reserved 活动预留且 expires_at > 当前时间
    ④ vacant   其余可租工位
    不可租（工位或所属单元 rentable=false）→ unavailable，不参与任何比率

三条口径上的硬约束，代码里各有一处断言/文档：
    * expiring_30d 的窗口是闭区间 [at_date, at_date + 30]，且靠 end_date 起租的续约可以豁免；
    * 预留只进 reserved 桶，既不进 occupancy 也不进 contracted 的分子；
    * 百分比保留 1 位小数（ROUND_HALF_UP），分母为 0 时返回 null 而不是 0.0。
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from time import perf_counter
from uuid import UUID

from .domain import (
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
from .errors import InvalidDateError, InvalidLeaseError, UnknownUnitError
from .schemas import (
    RateBlock,
    SpaceStatusResult,
    StationGroup,
    StationState,
    StatusCounts,
    UnitCounts,
    UnitGroup,
    UnitState,
)

#: 「30 天内到期」的窗口天数，闭区间：end_date - at_date ∈ [0, 30]。
EXPIRING_WINDOW_DAYS = 30

_ONE_DECIMAL = Decimal("0.1")

#: 整间出租单元的合并优先级：任一工位不可租 → 整个单元不可租。
_UNIT_PRIORITY = (
    StationStatus.LEASED,
    StationStatus.RESERVED,
    StationStatus.VACANT,
)


# --------------------------------------------------------------------------- #
# 比率
# --------------------------------------------------------------------------- #
def rate_block(numerator: int, denominator: int) -> RateBlock:
    """保留 1 位小数的百分比，同时回传分子分母。

    分母为 0（整个站点都不可租）时返回 ``rate_pct=None``：把「没有可租房源」
    报成 0% 出租率会让看板显示成「全部空置」，是错误结论。
    """
    if numerator < 0 or denominator < 0:
        raise ValueError("比率分子分母不能为负")
    if numerator > denominator:
        raise ValueError(f"分子 {numerator} 大于分母 {denominator}")
    if denominator == 0:
        return RateBlock(numerator=numerator, denominator=0, rate_pct=None)
    pct = (Decimal(numerator) * Decimal(100) / Decimal(denominator)).quantize(
        _ONE_DECIMAL, rounding=ROUND_HALF_UP
    )
    return RateBlock(numerator=numerator, denominator=denominator, rate_pct=float(pct))


# --------------------------------------------------------------------------- #
# 入参校验
# --------------------------------------------------------------------------- #
def _validate_at_date(at_date: date) -> None:
    if at_date is None:
        raise InvalidDateError("at_date 不能为空")
    if isinstance(at_date, datetime):
        # datetime 是 date 的子类，放过它会让「按天判定」静默带上时分秒
        raise InvalidDateError("at_date 必须是 date，不能是 datetime")
    if not isinstance(at_date, date):
        raise InvalidDateError(f"at_date 类型非法: {type(at_date)!r}")


def _lease_records(snapshot: SpaceSnapshot, site_id: UUID) -> list[Lease]:
    """只要 active 且属于本站点的租约；日期倒挂直接报错，不当作有效数据。"""
    kept: list[Lease] = []
    for lease in snapshot.leases:
        if lease.site_id != site_id:
            continue
        if lease.status is not LeaseStatus.ACTIVE:
            continue
        if lease.start_date > lease.end_date:
            raise InvalidLeaseError(
                f"lease {lease.id} 起租 {lease.start_date} 晚于到期 {lease.end_date}"
            )
        _ = lease.target_key  # 目标缺失时在这里抛
        kept.append(lease)
    return kept


def _aware(ts: datetime) -> datetime:
    return ts if ts.tzinfo is not None else ts.replace(tzinfo=timezone.utc)


# --------------------------------------------------------------------------- #
# 单工位判定
# --------------------------------------------------------------------------- #
def _empty_state(station: Station, unit: Unit) -> dict[str, object]:
    return dict(
        station_id=station.id,
        station_code=station.code,
        unit_id=unit.id,
        unit_code=unit.code,
        unit_kind=unit.kind,
        floor=station.floor,
        product_type=station.product_type,
    )


def _state_for_station(
    station: Station,
    unit: Unit,
    leases: list[Lease],
    reservations: list[Reservation],
    at_date: date,
    now: datetime,
) -> StationState:
    base = _empty_state(station, unit)

    if not station.rentable or not unit.rentable:
        return StationState(
            **base,
            status=StationStatus.UNAVAILABLE,
            unavailable_reason="not_rentable_station" if not station.rentable else "not_rentable_unit",
        )

    covering = [l for l in leases if l.start_date <= at_date <= l.end_date]
    if covering:
        # 数据上允许时间重叠，取「最晚到期」的那份，让判定稳定可复现
        lease = max(covering, key=lambda l: (l.end_date, l.start_date, str(l.id)))
        days_to_end = (lease.end_date - at_date).days
        in_window = days_to_end <= EXPIRING_WINDOW_DAYS  # 覆盖成立保证 days_to_end >= 0
        # 「已续约」= 同一对象上另有一份 active 租约，起租日晚于本租约到期日
        renewed = any(
            other.id != lease.id and other.start_date > lease.end_date for other in leases
        )
        return StationState(
            **base,
            status=StationStatus.LEASED,
            expiring_30d=in_window and not renewed,
            lease_id=lease.id,
            lease_start_date=lease.start_date,
            lease_end_date=lease.end_date,
        )

    upcoming = [l for l in leases if l.start_date > at_date]
    if upcoming:
        lease = min(upcoming, key=lambda l: (l.start_date, str(l.id)))
        return StationState(
            **base,
            status=StationStatus.LEASED,
            upcoming=True,
            lease_id=lease.id,
            lease_start_date=lease.start_date,
            lease_end_date=lease.end_date,
        )

    live = [
        r
        for r in reservations
        if r.status is ReservationStatus.ACTIVE and _aware(r.expires_at) > now
    ]
    if live:
        reservation = min(live, key=lambda r: (_aware(r.expires_at), str(r.id)))
        return StationState(
            **base,
            status=StationStatus.RESERVED,
            reservation_id=reservation.id,
            reservation_expires_at=_aware(reservation.expires_at),
        )

    return StationState(**base, status=StationStatus.VACANT)


# --------------------------------------------------------------------------- #
# 聚合
# --------------------------------------------------------------------------- #
def counts_for(states: list[StationState]) -> StatusCounts:
    leased = sum(1 for s in states if s.status is StationStatus.LEASED)
    upcoming = sum(1 for s in states if s.status is StationStatus.LEASED and s.upcoming)
    expiring = sum(1 for s in states if s.expiring_30d)
    reserved = sum(1 for s in states if s.status is StationStatus.RESERVED)
    vacant = sum(1 for s in states if s.status is StationStatus.VACANT)
    unavailable = sum(1 for s in states if s.status is StationStatus.UNAVAILABLE)
    return StatusCounts(
        total_stations=len(states),
        leased=leased,
        leased_covering=leased - upcoming,
        leased_upcoming=upcoming,
        expiring_30d=expiring,
        reserved=reserved,
        vacant=vacant,
        unavailable=unavailable,
        rentable_total=leased + reserved + vacant,
    )


def _whole_unit_status(
    unit: Unit, states: list[StationState], warnings: list[str]
) -> tuple[StationStatus, bool, bool, bool]:
    """整间出租单元取工位状态。

    任一工位不可租 → 整个单元不可租（整间出租不能只租一半）。
    其余按 leased > reserved > vacant 合并；工位状态不一致时置 mixed 供数据质量排查。
    """
    statuses = {s.status for s in states}
    mixed = len(statuses) > 1
    if mixed:
        detail = ", ".join(sorted(s.value for s in statuses))
        warnings.append(f"单元 {unit.code} 内工位状态不一致: {detail}")
    if not unit.rentable or any(s.status is StationStatus.UNAVAILABLE for s in states):
        return StationStatus.UNAVAILABLE, False, False, mixed
    for candidate in _UNIT_PRIORITY:
        if any(s.status is candidate for s in states):
            if candidate is StationStatus.LEASED:
                expiring = any(s.expiring_30d for s in states)
                upcoming = not mixed and all(
                    s.upcoming for s in states if s.status is StationStatus.LEASED
                )
                return candidate, expiring, upcoming, mixed
            return candidate, False, False, mixed
    return StationStatus.UNAVAILABLE, False, False, mixed


def _group_key(floor: str, product_type: str) -> tuple[str, str]:
    return (floor, product_type)


# --------------------------------------------------------------------------- #
# 主入口
# --------------------------------------------------------------------------- #
def compute_space_status(
    site_id: UUID,
    at_date: date,
    snapshot: SpaceSnapshot,
    *,
    now: datetime | None = None,
    include_stations: bool = False,
) -> SpaceStatusResult:
    """计算某站点某天的房态、出租率与分组汇总。

    Args:
        site_id: 站点。
        at_date: 判定基准日（date，不是 datetime）。
        snapshot: 本站点的单元/工位/租约/预留快照。
        now: 预留判定用的「当前时间」，默认取 UTC now；测试可注入。
        include_stations: 是否在结果里带上逐工位明细。

    Returns:
        SpaceStatusResult。

    Raises:
        InvalidDateError: at_date 为空或不是 date。
        UnknownUnitError: 工位指向本站点不存在的单元。
        InvalidLeaseError: 租约起止倒挂。
    """
    started = perf_counter()
    _validate_at_date(at_date)
    at_date = date(at_date.year, at_date.month, at_date.day)
    now = _aware(now) if now is not None else datetime.now(timezone.utc)

    units = [u for u in snapshot.units if u.site_id == site_id]
    stations = [s for s in snapshot.stations if s.site_id == site_id]
    units_by_id = {u.id: u for u in units}

    stations_by_unit: dict[UUID, list[Station]] = defaultdict(list)
    for station in stations:
        unit = units_by_id.get(station.unit_id)
        if unit is None:
            raise UnknownUnitError(station.id, station.unit_id)
        if station.site_id != unit.site_id:
            raise UnknownUnitError(station.id, station.unit_id)
        stations_by_unit[station.unit_id].append(station)

    active_leases = _lease_records(snapshot, site_id)
    leases_by_station: dict[UUID, list[Lease]] = defaultdict(list)
    for lease in active_leases:
        if lease.station_id is not None:
            leases_by_station[lease.station_id].append(lease)
        else:
            for member in stations_by_unit.get(lease.unit_id, ()):  # type: ignore[arg-type]
                leases_by_station[member.id].append(lease)

    reservations_by_station: dict[UUID, list[Reservation]] = defaultdict(list)
    for reservation in snapshot.reservations:
        if reservation.site_id != site_id:
            continue
        if reservation.station_id is not None:
            reservations_by_station[reservation.station_id].append(reservation)
        elif reservation.unit_id is not None:
            for member in stations_by_unit.get(reservation.unit_id, ()):
                reservations_by_station[member.id].append(reservation)

    warnings: list[str] = []
    states: list[StationState] = []
    for station in sorted(
        stations,
        key=lambda s: (
            s.floor,
            s.product_type,
            units_by_id[s.unit_id].code,
            s.code,
            str(s.id),
        ),
    ):
        unit = units_by_id[station.unit_id]
        states.append(
            _state_for_station(
                station,
                unit,
                leases_by_station.get(station.id, []),
                reservations_by_station.get(station.id, []),
                at_date,
                now,
            )
        )

    # 一次分组，单元聚合时不再对 3000 条明细做全表扫描
    states_by_unit: dict[UUID, list[StationState]] = defaultdict(list)
    for state in states:
        states_by_unit[state.unit_id].append(state)

    counts = counts_for(states)
    occupancy = rate_block(counts.leased_covering, counts.rentable_total)
    contracted = rate_block(counts.leased, counts.rentable_total)

    # ---- 单元口径 --------------------------------------------------------- #
    unit_states: list[UnitState] = []
    unit_statuses: list[StationStatus | None] = []
    for unit in sorted(units, key=lambda u: (u.floor, u.product_type, u.code, str(u.id))):
        member_states = states_by_unit.get(unit.id, [])
        member_counts = counts_for(member_states)
        if unit.is_whole_unit:
            status, expiring, upcoming, mixed = _whole_unit_status(unit, member_states, warnings)
            unit_statuses.append(status)
            unit_states.append(
                UnitState(
                    unit_id=unit.id,
                    unit_code=unit.code,
                    kind=unit.kind,
                    floor=unit.floor,
                    product_type=unit.product_type,
                    rentable=unit.rentable,
                    status=status,
                    expiring_30d=expiring,
                    upcoming=upcoming,
                    mixed=mixed,
                    station_count=len(member_states),
                    counts=member_counts,
                )
            )
        else:
            unit_statuses.append(None)
            unit_states.append(
                UnitState(
                    unit_id=unit.id,
                    unit_code=unit.code,
                    kind=unit.kind,
                    floor=unit.floor,
                    product_type=unit.product_type,
                    rentable=unit.rentable,
                    status=None,
                    station_count=len(member_states),
                    counts=member_counts,
                )
            )

    whole = [u for u in unit_states if u.status is not None]
    unit_counts = UnitCounts(
        total_units=len(unit_states),
        whole_unit_total=len(whole),
        workstation_area_units=len(unit_states) - len(whole),
        leased=sum(1 for u in whole if u.status is StationStatus.LEASED),
        expiring_30d=sum(1 for u in whole if u.expiring_30d),
        upcoming=sum(1 for u in whole if u.upcoming),
        reserved=sum(1 for u in whole if u.status is StationStatus.RESERVED),
        vacant=sum(1 for u in whole if u.status is StationStatus.VACANT),
        unavailable=sum(1 for u in whole if u.status is StationStatus.UNAVAILABLE),
    )

    # ---- 按楼层 × 产品类型汇总（工位口径） -------------------------------- #
    station_buckets: dict[tuple[str, str], list[StationState]] = defaultdict(list)
    for state in states:
        station_buckets[_group_key(state.floor, state.product_type)].append(state)
    station_groups = []
    for (floor, product_type), bucket in sorted(station_buckets.items()):
        bucket_counts = counts_for(bucket)
        station_groups.append(
            StationGroup(
                floor=floor,
                product_type=product_type,
                counts=bucket_counts,
                occupancy=rate_block(
                    bucket_counts.leased_covering, bucket_counts.rentable_total
                ),
                contracted=rate_block(bucket_counts.leased, bucket_counts.rentable_total),
            )
        )

    # ---- 按楼层 × 产品类型汇总（单元口径） -------------------------------- #
    unit_buckets: dict[tuple[str, str], list[UnitState]] = defaultdict(list)
    for unit_state in unit_states:
        unit_buckets[_group_key(unit_state.floor, unit_state.product_type)].append(unit_state)
    unit_groups = [
        UnitGroup(
            floor=floor,
            product_type=product_type,
            unit_total=sum(1 for u in bucket if u.status is not None),
            workstation_area_units=sum(1 for u in bucket if u.status is None),
            leased=sum(1 for u in bucket if u.status is StationStatus.LEASED),
            expiring_30d=sum(1 for u in bucket if u.expiring_30d),
            upcoming=sum(1 for u in bucket if u.upcoming),
            reserved=sum(1 for u in bucket if u.status is StationStatus.RESERVED),
            vacant=sum(1 for u in bucket if u.status is StationStatus.VACANT),
            unavailable=sum(1 for u in bucket if u.status is StationStatus.UNAVAILABLE),
        )
        for (floor, product_type), bucket in sorted(unit_buckets.items())
    ]

    duration_ms = (perf_counter() - started) * 1000.0
    return SpaceStatusResult(
        site_id=site_id,
        at_date=at_date,
        computed_at=now,
        duration_ms=round(duration_ms, 3),
        counts=counts,
        occupancy=occupancy,
        contracted=contracted,
        unit_counts=unit_counts,
        station_groups=station_groups,
        unit_groups=unit_groups,
        stations=states if include_stations else None,
        warnings=warnings,
    )
