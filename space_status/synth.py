"""确定性合成数据集：500 个单元 / 3000 个工位，用于性能验收。

全部为虚构数据，无任何真实企业或个人信息。UUID 用 uuid5 由序号派生，
同一 seed 每次生成完全一致，性能数字可复现。
"""

from __future__ import annotations

import random
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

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

_ORG = uuid.uuid5(uuid.NAMESPACE_URL, "https://example.invalid/org/demo")
_SITE = uuid.uuid5(uuid.NAMESPACE_URL, "https://example.invalid/site/demo")

BASELINE_DATE = date(2026, 3, 1)

# 500 单元 / 3000 工位的分配：50 个工位区 × 40 + 300 办公室 × 2 + 150 套间(100×3, 50×2)
AREA_COUNT = 50
AREA_STATIONS = 40
OFFICE_COUNT = 300
OFFICE_STATIONS = 2
SUITE_COUNT = 150
SUITE_STATIONS_BIG = 3
SUITE_BIG = 100


@dataclass(frozen=True, slots=True)
class DatasetShape:
    units: int
    stations: int


def _uid(*parts: object) -> uuid.UUID:
    return uuid.uuid5(uuid.NAMESPACE_URL, "https://example.invalid/space/" + "/".join(map(str, parts)))


def build_dataset(
    *,
    seed: int = 2454,
    at_date: date = BASELINE_DATE,
    org_id: uuid.UUID = _ORG,
    site_id: uuid.UUID = _SITE,
) -> SpaceSnapshot:
    """生成一份房态快照。

    状态分布大致为：已租覆盖 ~60%（其中 12% 落在 30 天内到期、4% 已续约）、
    已签待起租 ~8%、预留 ~9%、空置 ~9%、不可租 ~14%。
    """
    rng = random.Random(seed)
    units: list[Unit] = []
    stations: list[Station] = []
    leases: list[Lease] = []
    reservations: list[Reservation] = []

    offset = timedelta(days=1)

    def add_lease(station_id: uuid.UUID | None, unit_id: uuid.UUID | None, kind: int) -> None:
        """kind: 0 长期已租 / 1 30 天内到期 / 2 已续约的短约 / 3 待起租。"""
        n = len(leases)
        if kind == 0:
            start = at_date - timedelta(days=rng.randint(120, 500))
            end = at_date + timedelta(days=rng.randint(31, 420))
        elif kind == 1:
            start = at_date - timedelta(days=rng.randint(200, 400))
            end = at_date + timedelta(days=rng.randint(0, 30))
        elif kind == 2:
            start = at_date - timedelta(days=rng.randint(200, 400))
            end = at_date + timedelta(days=rng.randint(1, 20))
        else:
            start = at_date + timedelta(days=rng.randint(1, 60))
            end = start + timedelta(days=rng.randint(180, 365))
        leases.append(
            Lease(
                id=_uid("lease", n),
                site_id=site_id,
                start_date=start,
                end_date=end,
                status=LeaseStatus.ACTIVE,
                station_id=station_id,
                unit_id=unit_id,
            )
        )
        if kind == 2:
            # 续约：起租日晚于原约到期日一天
            leases.append(
                Lease(
                    id=_uid("lease", n, "renewal"),
                    site_id=site_id,
                    start_date=end + offset,
                    end_date=end + offset + timedelta(days=365),
                    status=LeaseStatus.ACTIVE,
                    station_id=station_id,
                    unit_id=unit_id,
                )
            )

    def add_reservation(station_id: uuid.UUID | None, unit_id: uuid.UUID | None) -> None:
        n = len(reservations)
        reservations.append(
            Reservation(
                id=_uid("res", n),
                site_id=site_id,
                status=ReservationStatus.ACTIVE,
                expires_at=datetime.now(timezone.utc) + timedelta(hours=rng.randint(2, 240)),
                station_id=station_id,
                unit_id=unit_id,
            )
        )

    def station_target(kind: UnitKind, station_id: uuid.UUID, unit_id: uuid.UUID):
        return (station_id, None) if kind is UnitKind.WORKSTATION_AREA else (None, unit_id)

    def add_unit(kind: UnitKind, idx: int, station_count: int, rentable: bool) -> None:
        floor = f"F{rng.randint(1, 12)}"
        product = rng.choice(["standard", "premium", "flex"])
        unit = Unit(
            id=_uid("unit", idx),
            site_id=site_id,
            code=f"{kind.value[:2].upper()}-{idx:04d}",
            kind=kind,
            floor=floor,
            product_type=product,
            rentable=rentable,
        )
        units.append(unit)
        for j in range(station_count):
            stations.append(
                Station(
                    id=_uid("station", idx, j),
                    site_id=site_id,
                    unit_id=unit.id,
                    code=f"{unit.code}-S{j + 1:02d}",
                    floor=floor,
                    product_type=product,
                    rentable=rentable,
                )
            )

        if not rentable:
            return
        if kind.is_whole_unit:
            roll = rng.random()
            target = (None, unit.id)
            if roll < 0.60:
                add_lease(*target, 0)
            elif roll < 0.66:
                add_lease(*target, 1)
            elif roll < 0.70:
                add_lease(*target, 2)
            elif roll < 0.78:
                add_lease(*target, 3)
            elif roll < 0.88:
                add_reservation(*target)
        else:
            for j in range(station_count):
                station_id = _uid("station", idx, j)
                roll = rng.random()
                if roll < 0.58:
                    add_lease(station_id, None, 0)
                elif roll < 0.64:
                    add_lease(station_id, None, 1)
                elif roll < 0.68:
                    add_lease(station_id, None, 2)
                elif roll < 0.74:
                    add_lease(station_id, None, 3)
                elif roll < 0.84:
                    add_reservation(station_id, None)

    idx = 0
    for _ in range(AREA_COUNT):
        idx += 1
        add_unit(UnitKind.WORKSTATION_AREA, idx, AREA_STATIONS, rentable=True)
    for _ in range(OFFICE_COUNT):
        idx += 1
        add_unit(UnitKind.OFFICE, idx, OFFICE_STATIONS, rentable=rng.random() > 0.10)
    for n in range(SUITE_COUNT):
        idx += 1
        size = SUITE_STATIONS_BIG if n < SUITE_BIG else 2
        add_unit(UnitKind.SUITE, idx, size, rentable=rng.random() > 0.15)

    return SpaceSnapshot(
        units=tuple(units),
        stations=tuple(stations),
        leases=tuple(leases),
        reservations=tuple(reservations),
    )


def dataset_shape(snapshot: SpaceSnapshot) -> DatasetShape:
    return DatasetShape(units=len(snapshot.units), stations=len(snapshot.stations))
